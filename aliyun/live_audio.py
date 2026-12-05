#!/usr/bin/env python3
"""aliyun Qwen-Audio-Live 实时语音 demo：把一段录音发给 qwen-audio-3.1-live，收回语音和字幕。

用法:
    export DASHSCOPE_WORKSPACE_ID=llm-xxxxxxxxxxxx
    python3 aliyun/live_audio.py input.wav
    python3 aliyun/live_audio.py input.pcm --out reply.wav
    python3 aliyun/live_audio.py input.wav --json

输入要求 16 kHz、16 位、单声道 PCM（`.wav` 或裸 PCM），可用 ffmpeg 转换：
    ffmpeg -i input.m4a -ar 16000 -ac 1 -c:a pcm_s16le input.wav

默认走共享入口 wss://maas.qianwenaiapi.com/api-ws/v1/live；也可以设置环境变量
DASHSCOPE_WORKSPACE_ID（或 --workspace）改走官方百炼的业务空间专属域名。

凭证读取顺序：环境变量 ALIYUN_API_KEY → 同目录 .apikey。
实现只用标准库（自带最小 WebSocket 客户端），无需 pip 安装依赖。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import sys
import time
import uuid
import wave
from pathlib import Path
from urllib.parse import quote, urlsplit

PROVIDER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROVIDER_DIR.parent))

from probe import ProbeError, load_api_key, load_provider, mask  # noqa: E402

DEFAULT_MODEL = "qwen-audio-3.1-live"  # URL 参数，选择 Qwen-Audio-Live 服务入口
DEFAULT_FRONT_MODEL = "qwen-audio-4.0-realtime-preview"  # session.model，双工前台模型
SHARED_HOST = "maas.qianwenaiapi.com"  # 共享入口，不需要业务空间 ID
SILENCE_SECONDS = 3  # 录音发完后补静音，让服务端判定用户说完
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
FRAME_BYTES = 640  # 20 ms @ 16 kHz 16-bit mono
TRIM_THRESHOLD = 300  # 裁静音阈值，约 -41 dBFS
TRIM_PAD_SECONDS = 0.25


# ---------------------------------------------------------------- WebSocket


class WebSocket:
    """够用就好的 RFC 6455 客户端：文本帧、分片、ping/pong、close。"""

    def __init__(self, url: str, api_key: str, timeout: float = 20.0):
        parts = urlsplit(url)
        if parts.scheme not in ("ws", "wss"):
            raise ProbeError(f"WebSocket URL 必须是 ws:// 或 wss://: {url}")
        host = parts.hostname or ""
        port = parts.port or (443 if parts.scheme == "wss" else 80)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query

        raw = socket.create_connection((host, port), timeout=timeout)
        if parts.scheme == "wss":
            raw = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        raw.settimeout(timeout)
        self.sock = raw
        self._buf = b""
        self._fragment = b""
        self._fragment_opcode = 0
        self.closed = False

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"Authorization: Bearer {api_key}\r\n"
            "User-Agent: maas-101-live-demo/1.0\r\n"
            "\r\n"
        )
        raw.sendall(request.encode("ascii"))
        header = self._read_handshake()
        status = header.split("\r\n", 1)[0]
        if " 101 " not in status:
            body = self._buf[:600].decode("utf-8", "replace")
            raise ProbeError(f"WebSocket 握手失败: {status}\n{header[:800]}\n{body}")
        expected = base64.b64encode(
            hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        if expected not in header:
            raise ProbeError("WebSocket 握手失败: Sec-WebSocket-Accept 不匹配")

    def _read_handshake(self) -> str:
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ProbeError("WebSocket 握手时连接被关闭")
            data += chunk
            if len(data) > 65536:
                raise ProbeError("WebSocket 握手响应过大")
        header, self._buf = data.split(b"\r\n\r\n", 1)
        return header.decode("latin-1")

    def _next_frame(self) -> tuple[bool, int, bytes] | None:
        """从缓冲区解析一个完整帧；数据不够时返回 None（不消费半帧，避免超时后错位）。"""
        buf = self._buf
        if len(buf) < 2:
            return None
        b1, b2 = buf[0], buf[1]
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        pos = 2
        if length == 126:
            if len(buf) < pos + 2:
                return None
            length = struct.unpack(">H", buf[pos:pos + 2])[0]
            pos += 2
        elif length == 127:
            if len(buf) < pos + 8:
                return None
            length = struct.unpack(">Q", buf[pos:pos + 8])[0]
            pos += 8
        mask = b""
        if masked:
            if len(buf) < pos + 4:
                return None
            mask, pos = buf[pos:pos + 4], pos + 4
        if len(buf) < pos + length:
            return None
        payload = buf[pos:pos + length]
        self._buf = buf[pos + length:]
        if masked:
            payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
        return fin, opcode, payload

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        header = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
        self.sock.sendall(bytes(header) + mask + masked)

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def recv_text(self, timeout: float) -> str | None:
        """返回文本消息；超时抛 TimeoutError；连接关闭返回 None。"""
        deadline = time.monotonic() + timeout
        while True:
            frame = self._next_frame()
            if frame is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("WebSocket 读取超时")
                self.sock.settimeout(remaining)
                chunk = self.sock.recv(65536)
                if not chunk:
                    self.closed = True
                    return None
                self._buf += chunk
                continue
            fin, opcode, payload = frame
            if opcode == 0x9:  # ping
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode == 0x8:  # close
                try:
                    self._send_frame(0x8, b"")
                except OSError:
                    pass
                self.closed = True
                return None
            if opcode in (0x1, 0x2):
                self._fragment = payload
                self._fragment_opcode = opcode
            elif opcode == 0x0:
                self._fragment += payload
            else:
                continue
            if not fin:
                continue
            data, opcode = self._fragment, self._fragment_opcode
            self._fragment = b""
            if opcode == 0x1:
                return data.decode("utf-8", "replace")
            # 二进制帧在 Qwen-Audio-Live 协议里不使用，忽略

    def close(self) -> None:
        if not self.closed:
            try:
                self._send_frame(0x8, b"")
            except OSError:
                pass
            self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------- 音频与事件


def read_pcm(path: Path) -> bytes:
    """读取 16 kHz / 16-bit / 单声道 PCM；WAV 会先校验参数。"""
    if not path.exists():
        raise ProbeError(f"输入文件不存在: {path}")
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as w:
                channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
                frames = w.readframes(w.getnframes())
        except wave.Error as e:
            raise ProbeError(f"无法解析 WAV: {e}") from None
        if (channels, width, rate) != (1, 2, 16000):
            raise ProbeError(
                f"需要 16 kHz / 16-bit / 单声道，当前是 {rate} Hz / {width * 8}-bit / {channels} 声道；"
                f"先转换: ffmpeg -i {path} -ar 16000 -ac 1 -c:a pcm_s16le out.wav"
            )
    else:
        frames = path.read_bytes()
    if not frames or len(frames) % 2:
        raise ProbeError("PCM 数据为空或长度不是 16-bit 样本的整数倍")
    return frames


def send(ws: WebSocket, event_type: str, **payload) -> None:
    ws.send_text(json.dumps({"type": event_type, "event_id": uuid.uuid4().hex, **payload}))


def wait_session_updated(ws: WebSocket, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProbeError("等待 session.updated 超时")
        try:
            raw = ws.recv_text(remaining)
        except TimeoutError:
            raise ProbeError("等待 session.updated 超时") from None
        if raw is None:
            raise ProbeError("服务端在会话建立前关闭了连接")
        event = json.loads(raw)
        kind = event.get("type")
        if kind == "session.updated":
            return
        if kind == "session.closed":
            raise ProbeError(f"服务端关闭会话: {json.dumps(event, ensure_ascii=False)}")
        if kind == "error":
            raise ProbeError(f"服务端错误: {json.dumps(event.get('error'), ensure_ascii=False)}")


def converse(ws: WebSocket, pcm: bytes, reply_timeout: float, quiet: bool = False) -> tuple[bytes, str]:
    """按实时节奏上传录音，收集回复音频与字幕。"""
    audio = pcm + bytes(32000 * SILENCE_SECONDS)  # 补 3 秒静音
    start = time.monotonic()
    deadline = start + len(audio) / 32000 + reply_timeout
    offset = 0
    reply_audio = bytearray()
    transcript: list[str] = []

    while time.monotonic() < deadline:
        now = time.monotonic()
        while offset < len(audio) and now >= start + offset / 32000:
            frame = audio[offset:offset + FRAME_BYTES]
            send(ws, "session.input_audio.append", audio=base64.b64encode(frame).decode("ascii"))
            offset += len(frame)
        try:
            raw = ws.recv_text(0.02 if offset < len(audio) else 0.25)
        except TimeoutError:
            continue
        if raw is None:
            break
        event = json.loads(raw)
        kind = event.get("type")
        if kind == "session.output_audio.delta":
            reply_audio += base64.b64decode(event.get("delta") or "")
        elif kind == "session.output_transcript.delta":
            chunk = event.get("delta") or ""
            if chunk:
                transcript.append(chunk)
                if not quiet:
                    print(chunk, end="", flush=True)
        elif kind == "session.closed":
            break
        elif kind == "error":
            raise ProbeError(f"服务端错误: {json.dumps(event.get('error'), ensure_ascii=False)}")

    if transcript and not quiet:
        print(flush=True)
    if not reply_audio:
        raise ProbeError(f"未收到语音回复（等待 {reply_timeout:.0f}s）；确认输入是 16 kHz PCM 且会话已建立")
    return bytes(reply_audio), "".join(transcript).strip()


def save_pcm_wav(path: Path, pcm: bytes, rate: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        w.writeframes(pcm)


def trim_silence(pcm: bytes, rate: int = 24000) -> bytes:
    """裁掉首尾静音，保留 0.25s 余量；全静音时返回空。"""
    if not pcm:
        return b""
    pcm = pcm[: len(pcm) // 2 * 2]  # 忽略可能出现的半个样本
    first = last = None
    for i, (sample,) in enumerate(struct.iter_unpack("<h", pcm)):
        if abs(sample) > TRIM_THRESHOLD:
            if first is None:
                first = i
            last = i
    if first is None or last is None:
        return b""
    pad = int(rate * TRIM_PAD_SECONDS)
    start = max(0, first - pad)
    end = min(len(pcm) // 2, last + pad + 1)
    return pcm[start * 2:end * 2]


# ---------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Qwen-Audio-Live 实时语音 demo")
    parser.add_argument("input", help="16 kHz / 16-bit / 单声道录音（.wav 或裸 PCM）")
    parser.add_argument(
        "--workspace",
        default=os.environ.get("DASHSCOPE_WORKSPACE_ID", ""),
        help="官方百炼业务空间 ID（llm-...）；不填则走共享入口 maas.qianwenaiapi.com",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"服务入口模型，默认 {DEFAULT_MODEL}")
    parser.add_argument("--front-model", default=DEFAULT_FRONT_MODEL, help="前台语音模型 session.model")
    parser.add_argument(
        "--turn-detection",
        default="duplex",
        help="turn_detection.type，默认 duplex（文档推荐的全双工模式）",
    )
    parser.add_argument("--out", default="reply.wav", help="回复音频保存路径，默认 reply.wav")
    parser.add_argument("--timeout", type=float, default=15.0, help="录音发完后等待回复的秒数")
    parser.add_argument("--keep-silence", action="store_true", help="不裁剪回复音频首尾的静音")
    parser.add_argument("--ws-url", help="覆盖完整 WebSocket URL（调试用）")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    say = (lambda *a, **k: None) if args.json else (lambda *a, **k: print(*a, **k, file=sys.stderr))

    try:
        cfg = load_provider(PROVIDER_DIR)
        key, key_source = load_api_key(cfg, PROVIDER_DIR)
        if args.ws_url:
            url = args.ws_url
        elif args.workspace:
            url = (
                f"wss://{args.workspace}.cn-beijing.maas.aliyuncs.com"
                f"/api-ws/v1/live?model={quote(args.model)}"
            )
        else:
            url = f"wss://{SHARED_HOST}/api-ws/v1/live?model={quote(args.model)}"
        pcm = read_pcm(Path(args.input).expanduser())
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2

    say("provider: aliyun")
    say(f"endpoint: {url}")
    say(f"api key : {mask(key)} ({key_source})")
    say(f"input   : {len(pcm) / 32000:.2f}s 16kHz mono PCM")

    ws = None
    try:
        ws = WebSocket(url, key, timeout=args.timeout)
        send(
            ws,
            "session.update",
            session={
                "model": args.front_model,
                "modalities": ["text", "audio"],
                "turn_detection": {"type": args.turn_detection},
                "delegation": {"type": "client"},
            },
        )
        wait_session_updated(ws, args.timeout)
        say(f"session : ready (front model {args.front_model})")
        say("transcript:")
        raw_reply, transcript = converse(ws, pcm, args.timeout, quiet=args.json)
        reply = raw_reply if args.keep_silence else trim_silence(raw_reply)
        if not reply:
            raise ProbeError("回复音频全是静音；用 --keep-silence 保留原始数据检查")

        out_path = Path(args.out).expanduser().resolve()
        save_pcm_wav(out_path, reply)
        send(ws, "session.close")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                if ws.recv_text(max(0.01, deadline - time.monotonic())) is None:
                    break
            except TimeoutError:
                break
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    except TimeoutError:
        print("❌ 网络读取超时", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"❌ 网络错误: {e}", file=sys.stderr)
        return 1
    finally:
        if ws is not None:
            ws.close()

    if args.json:
        print(
            json.dumps(
                {
                    "provider": "aliyun",
                    "endpoint": url,
                    "service_model": args.model,
                    "front_model": args.front_model,
                    "input_seconds": round(len(pcm) / 32000, 2),
                    "transcript": transcript,
                    "output": str(out_path),
                    "output_seconds": round(len(reply) / 48000, 2),
                    "raw_output_seconds": round(len(raw_reply) / 48000, 2),
                    "ok": True,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        detail = f"{len(reply) / 48000:.2f}s, 24kHz"
        if len(reply) != len(raw_reply):
            detail += f"（原始 {len(raw_reply) / 48000:.2f}s，已裁静音）"
        say(f"reply   : {out_path} ({detail})")
        print(f"✅ {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
