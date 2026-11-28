#!/usr/bin/env python3
"""agnes 文生图脚本：把自然语言提示词变成图片并保存到本地。

用法:
    python3 agnes/text2image.py "日出时分薄雾峡谷上方的发光浮空城市"
    python3 agnes/text2image.py "极简红色苹果" --size 2K --ratio 16:9
    python3 agnes/text2image.py "赛博朋克猫" --n 2 --out ./pics
    python3 agnes/text2image.py "海报草稿" --json

凭证读取顺序：环境变量 AGNES_API_KEY → 同目录 .apikey。
Endpoint 与默认模型读取 provider.json，可用 --base-url / --model 覆盖。

stdout 只输出保存成功的绝对路径（每行一个），诊断信息走 stderr；
--json 输出完整结果，便于脚本或 Agent 解析。
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

PROVIDER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROVIDER_DIR.parent))

from probe import ProbeError, http_json, load_api_key, load_provider, mask  # noqa: E402

DEFAULT_MODEL = "agnes-image-2.5-flash"
DEFAULT_SIZE = "1K"
DEFAULT_RATIO = "1:1"
DEFAULT_OUT = "agnes-images"
SIZES = ("1K", "2K", "3K", "4K")
RATIOS = ("1:1", "3:4", "4:3", "16:9", "9:16", "2:3", "3:2", "21:9")
MAX_BYTES = 40 * 1024 * 1024


def sniff_extension(data: bytes) -> str:
    """从文件头判断图片格式，返回带点的扩展名。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith(b"GIF8"):
        return ".gif"
    return ".png"


def generate(base_url: str, key: str, model: str, prompt: str, size: str, ratio: str, timeout: float) -> dict:
    """请求一次文生图，返回 API 的 JSON 响应。"""
    payload = {"model": model, "prompt": prompt, "size": size, "ratio": ratio}
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    return http_json(base_url.rstrip("/") + "/images/generations", headers, payload, timeout)


def request_base64(base_url: str, key: str, model: str, prompt: str, size: str, ratio: str, timeout: float) -> bytes:
    """URL 下载失败时的兜底：要求服务端直接返回 Base64。"""
    payload = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "ratio": ratio,
        "return_base64": True,
    }
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    data = http_json(base_url.rstrip("/") + "/images/generations", headers, payload, timeout)
    b64 = ((data.get("data") or [{}])[0] or {}).get("b64_json") or ""
    if not b64:
        raise ProbeError("服务端未返回 b64_json")
    return base64.b64decode(b64)


def download(url: str, timeout: float) -> bytes:
    """下载结果图片，网络错误重试一次。"""
    last: Exception | None = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                data = resp.read()
            if not data:
                raise ProbeError(f"下载到空文件: {url}")
            return data
        except (urllib.error.URLError, TimeoutError, ProbeError) as e:
            last = e
            if attempt == 0:
                time.sleep(1.0)
    raise ProbeError(f"下载图片失败: {last}")


def fetch_bytes(base_url: str, key: str, model: str, prompt: str, size: str, ratio: str, timeout: float) -> tuple[bytes, dict]:
    """取一次生成结果：优先 URL，下载失败则改用 Base64 重试一次。"""
    resp = generate(base_url, key, model, prompt, size, ratio, timeout)
    item = (resp.get("data") or [{}])[0] or {}
    b64 = item.get("b64_json") or ""
    if b64:
        return base64.b64decode(b64), resp
    url = item.get("url") or ""
    if not url:
        raise ProbeError(f"响应里既没有 url 也没有 b64_json: {json.dumps(resp, ensure_ascii=False)[:600]}")
    try:
        return download(url, timeout), resp
    except ProbeError:
        return request_base64(base_url, key, model, prompt, size, ratio, timeout), resp


def target_paths(out: str, count: int) -> list[Path]:
    """解析 --out：单张且写了扩展名时当作文件，否则当作输出目录。"""
    target = Path(out).expanduser()
    is_file = target.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    if count == 1 and is_file:
        target.parent.mkdir(parents=True, exist_ok=True)
        return [target.resolve()]
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    names = [target / f"agnes-{stamp}{'' if count == 1 else f'-{i + 1}'}.png" for i in range(count)]
    return [p.resolve() for p in names]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="agnes 文生图：把提示词生成图片并保存到本地")
    parser.add_argument("prompt", nargs="+", help="自然语言提示词；也可通过 stdin 传入")
    parser.add_argument("--model", default=None, help=f"图像模型，默认读 provider.json 或 {DEFAULT_MODEL}")
    parser.add_argument("--size", default=DEFAULT_SIZE, choices=SIZES, help="输出尺寸档位（默认 1K）")
    parser.add_argument("--ratio", default=DEFAULT_RATIO, choices=RATIOS, help="宽高比（默认 1:1）")
    parser.add_argument("--n", type=int, default=1, help="生成张数，1-4（顺序请求，默认 1）")
    parser.add_argument("--out", default=DEFAULT_OUT, help=f"输出文件或目录（默认 ./{DEFAULT_OUT}/）")
    parser.add_argument("--base-url", default=None, help="覆盖 provider.json 中的 base_url")
    parser.add_argument("--timeout", type=float, default=300.0, help="单次请求超时秒数（默认 300）")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not 1 <= args.n <= 4:
        print("❌ --n 需在 1-4 之间", file=sys.stderr)
        return 2
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        print("❌ 提示词为空", file=sys.stderr)
        return 2

    say = (lambda *a: None) if args.json else (lambda *a: print(*a, file=sys.stderr))

    try:
        cfg = load_provider(PROVIDER_DIR)
        key, key_source = load_api_key(cfg, PROVIDER_DIR)
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2

    base_url = (args.base_url or cfg["base_url"]).rstrip("/")
    model = args.model or cfg.get("default_models", {}).get("image") or DEFAULT_MODEL
    paths = target_paths(args.out, args.n)

    say(f"provider: {cfg['name']}")
    say(f"endpoint: {base_url}")
    say(f"api key : {mask(key)} ({key_source})")
    say(f"model   : {model}  size={args.size} ratio={args.ratio} n={args.n}")
    say(f"prompt  : {prompt}")
    say("生成中…（1K 约 10-20 秒，4K 可能超过 1 分钟）")

    started = time.time()
    files: list[dict] = []
    for i, path in enumerate(paths):
        try:
            data, resp = fetch_bytes(base_url, key, model, prompt, args.size, args.ratio, args.timeout)
        except ProbeError as e:
            print(f"❌ 第 {i + 1} 张生成失败: {e}", file=sys.stderr)
            return 1
        if len(data) > MAX_BYTES:
            print(f"❌ 图片过大（{len(data)} 字节）: {path}", file=sys.stderr)
            return 1
        path = path.with_suffix(sniff_extension(data)) if path.suffix == ".png" else path
        path.write_bytes(data)
        say(f"保存: {path} ({len(data) / 1024:.0f} KB)")
        files.append(
            {
                "path": str(path),
                "bytes": len(data),
                "model": resp.get("model", model),
                "task_id": resp.get("task_id"),
            }
        )

    elapsed = round(time.time() - started, 1)
    if args.json:
        print(
            json.dumps(
                {
                    "provider": cfg["name"],
                    "base_url": base_url,
                    "api_key": mask(key),
                    "model": model,
                    "prompt": prompt,
                    "size": args.size,
                    "ratio": args.ratio,
                    "elapsed_seconds": elapsed,
                    "files": files,
                    "ok": True,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for f in files:
            print(f["path"])
        say(f"✅ {len(files)} 张完成，用时 {elapsed}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
