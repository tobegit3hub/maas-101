#!/usr/bin/env python3
"""execute_with_decision.py：先用 decision-model 选路，再执行对应动作。

流程（一次前向的 System One 决策，见 aliyun/test_decision.py）：
    1. 调 decision-model，拿到 direct_reply / execute_with_llm / execute_with_harness
    2. 按决策分流：
       - direct_reply         什么都不做，直接退出（不调 LLM、不调 harness）
       - execute_with_llm     把用户输入包成一次 chat 请求，调 qwen3.8-flash 并打印回答
       - execute_with_harness 执行本地命令 `dsh --profile headless <输入>` 并打印输出

用法:
    python3 execute_with_decision.py "你好"
    python3 execute_with_decision.py "把这段话翻译成中文：hello world"
    python3 execute_with_decision.py "修一下这个 bug 并补测试"
    echo "列出当前目录文件" | python3 execute_with_decision.py
    python3 execute_with_decision.py --json "解释一下幂等"

端点默认共享入口 maas.qianwenaiapi.com，凭证复用 aliyun/.apikey；
`dsh` 需要 PATH 里可用，并按其自身要求配置模型凭证。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent
ALIYUN_DIR = DEMO_DIR.parent
ROOT = ALIYUN_DIR.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(DEMO_DIR))

from decision import (  # noqa: E402
    DEFAULT_MODEL,
    OFFICIAL_BASE,
    SHARED_BASE,
    build_payload,
    decision_endpoint,
    extract,
)
from probe import ProbeError, chat_openai, http_json, load_api_key, load_provider  # noqa: E402

CHAT_MODEL = "qwen3.8-flash"
HARNESS_CMD = ("dsh", "--profile", "headless")


def decide(text: str, model: str, base_url: str, key: str, timeout: float) -> dict:
    """调 decision-model，返回决策与概率。"""
    data = http_json(
        decision_endpoint(base_url),
        {"Authorization": f"Bearer {key}", "Accept": "application/json"},
        build_payload(model, text),
        timeout=timeout,
    )
    choice, confidence, probabilities = extract(data)
    return {
        "decision": choice,
        "confidence": confidence,
        "probabilities": probabilities,
        "model": data.get("model", model),
        "request_id": data.get("request_id"),
    }


def run_llm(text: str, base_url: str, key: str, model: str, timeout: float) -> dict:
    """把用户输入包成一次 chat 请求，返回模型输出。"""
    reply = chat_openai(base_url, key, model, text, timeout)
    if not reply["content"]:
        raise ProbeError("qwen 返回了空内容")
    return reply


def run_harness(text: str, timeout: float) -> dict:
    """执行 `dsh --profile headless <text>`，返回退出码与输出。"""
    cmd = [*HARNESS_CMD, text]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        raise ProbeError("找不到 dsh 命令，请确认已安装并在 PATH 中") from None
    except subprocess.TimeoutExpired:
        raise ProbeError(f"dsh 执行超时（{timeout:.0f}s）") from None
    result = {
        "command": cmd,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }
    if proc.returncode != 0 and not proc.stdout.strip():
        raise ProbeError(f"dsh 退出码 {proc.returncode}\n{proc.stderr.strip()[:1200]}")
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="decision-model 选路 + 对应执行（LLM 或 dsh harness）",
    )
    parser.add_argument("text", nargs="?", help="任务文本；省略时从 stdin 读取")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON 结果")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"决策模型，默认 {DEFAULT_MODEL}")
    parser.add_argument("--chat-model", default=CHAT_MODEL, help=f"LLM 模型，默认 {CHAT_MODEL}")
    parser.add_argument(
        "--workspace",
        default=os.environ.get("DASHSCOPE_WORKSPACE_ID", ""),
        help="官方百炼业务空间 ID；不填则走共享入口 maas.qianwenaiapi.com",
    )
    parser.add_argument("--base-url", help="覆盖 compatible-mode base URL")
    parser.add_argument("--timeout", type=float, default=60.0, help="决策/LLM 请求超时秒数")
    parser.add_argument("--harness-timeout", type=float, default=600.0, help="dsh 执行超时秒数")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    text = (args.text or "").strip()
    if not text:
        if sys.stdin.isatty():
            parser.error("请提供任务文本，或通过 stdin 传入")
        text = sys.stdin.read().strip()
    if not text:
        print("❌ 任务文本为空", file=sys.stderr)
        return 2

    log = (lambda *a, **k: None) if args.json else (lambda *a, **k: print(*a, **k, file=sys.stderr))

    try:
        cfg = load_provider(ALIYUN_DIR)
        key, _ = load_api_key(cfg, ALIYUN_DIR)
        if args.base_url:
            base = args.base_url
        elif args.workspace:
            base = OFFICIAL_BASE.format(workspace=args.workspace)
        else:
            base = SHARED_BASE

        routed = decide(text, args.model, base, key, args.timeout)
        decision = routed["decision"]
        log(f"[decision] {decision} (confidence {routed['confidence']:.4f})")

        if decision == "direct_reply":
            # 直接回答：这里什么都不做，交给调用方处理。
            if args.json:
                print(json.dumps({"input": text, **routed, "action": "none", "ok": True},
                                 ensure_ascii=False, indent=2))
            return 0

        if decision == "execute_with_llm":
            llm = run_llm(text, base, key, args.chat_model, args.timeout)
            if args.json:
                print(json.dumps({
                    "input": text, **routed, "action": "llm",
                    "chat_model": llm["served_model"],
                    "content": llm["content"],
                    "usage": llm["usage"],
                    "ok": True,
                }, ensure_ascii=False, indent=2))
            else:
                print(llm["content"])
            return 0

        harness = run_harness(text, args.harness_timeout)
        if args.json:
            print(json.dumps({
                "input": text, **routed, "action": "harness",
                "command": harness["command"],
                "returncode": harness["returncode"],
                "content": harness["stdout"],
                "stderr": harness["stderr"],
                "ok": harness["returncode"] == 0,
            }, ensure_ascii=False, indent=2))
        else:
            # 成功时只输出答案；失败时把 dsh 的诊断信息带到 stderr。
            if harness["returncode"] != 0 and harness["stderr"].strip():
                print(harness["stderr"].rstrip(), file=sys.stderr)
            sys.stdout.write(harness["stdout"])
            if harness["stdout"] and not harness["stdout"].endswith("\n"):
                print()
        return harness["returncode"]
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"❌ 网络错误: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
