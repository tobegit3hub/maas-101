#!/usr/bin/env python3
"""decision-model 决策 demo：根据任务难度选择执行路径。

输入一段任务文本，输出三选一：
    direct_reply          简单问候/闲聊/直接回答，不调用 LLM，也不需要工具
    execute_with_llm      一次 LLM 调用或一次单步工具调用即可完成（含分析、搜索、读写单个文件）
    execute_with_harness  需要改代码或生成代码、多步骤工具执行，走完整 agent 循环

原先的 execute_without_thinking / execute_with_thinking 已合并为 execute_with_llm，
模型不再区分“调用 LLM 时要不要思考”。

用法:
    python3 aliyun/execute_tool_decision/decision.py "你好，介绍一下你自己"
    python3 aliyun/execute_tool_decision/decision.py "分析这个报错并给出修复方案"
    echo "跨模块重构并补测试" | python3 aliyun/execute_tool_decision/decision.py
    python3 aliyun/execute_tool_decision/decision.py --json "..."
    python3 aliyun/execute_tool_decision/decision.py --quiet "..."   # 只输出决策名

端点默认用共享入口 maas.qianwenaiapi.com；官方百炼要业务空间专属域名
（--workspace 或 DASHSCOPE_WORKSPACE_ID）。凭证复用 aliyun/.apikey。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent
ALIYUN_DIR = DEMO_DIR.parent
ROOT = ALIYUN_DIR.parent
sys.path.insert(0, str(ROOT))

from probe import ProbeError, http_json, load_api_key, load_provider  # noqa: E402

DEFAULT_MODEL = "decision-model"
SHARED_BASE = "https://maas.qianwenaiapi.com/compatible-mode/v1"
OFFICIAL_BASE = "https://{workspace}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"

MODES = (
    "direct_reply",
    "execute_with_llm",
    "execute_with_harness",
)

CRITERIA = {
    "direct_reply": (
        "简单问候、闲聊、寒暄，或无需推理的概念解释、简单事实，"
        "既不需要调用工具，也不需要 LLM 生成回答。"
        "例：你好、在吗、谢谢、介绍一下你自己。"
    ),
    "execute_with_llm": (
        "一次 LLM 调用，或一次明确的工具调用（单步）即可完成：需要模型理解、推理、"
        "分析、写作或翻译，但不改动代码、不需要多步有依赖的执行。"
        "典型包括单步工具调用，如列出本地目录、读取指定文件、运行一条给定命令、"
        "访问给定 URL、搜索新闻或网页、查天气；也包括纯 LLM 任务，"
        "如解释代码、分析报错根因、比较两个方案、润色或翻译文字。"
    ),
    "execute_with_harness": (
        "需要修改代码、生成代码，或跨文件、多步骤、长链条地操作环境，"
        "依赖规划—执行—验证—迭代的完整 agent 循环。"
        "例：修 bug 并改代码、实现新功能、跨模块重构、框架迁移、"
        "端到端排查、实现功能并补测试、批量修改多个文件。"
    ),
}

INSTRUCTIONS = (
    "你是编码 Agent 的任务路由器。阅读用户输入，判断完成任务所需的执行方式，"
    "在三个选项中选择最匹配的一个。只依据任务本身是否需要调用工具、"
    "是否需要改代码/生成代码、以及步骤数量来判断："
    "简单问候和无需工具的直接回答选 direct_reply；"
    "一次 LLM 调用、或一次单步工具调用就能完成（哪怕需要推理），"
    "例如列目录、读文件、运行一条命令、搜索新闻、访问网页、翻译润色，选 execute_with_llm；"
    "一旦要改代码、生成代码，或需要多个有依赖的工具步骤，就选 execute_with_harness。"
    "不要因为输入很长或措辞复杂就选择更重的路径。"
)


def build_payload(model: str, text: str) -> dict:
    return {
        "model": model,
        "state": text,
        "questions": {
            "decision": {
                "type": "choice",
                "instructions": INSTRUCTIONS,
                "criteria": CRITERIA,
            }
        },
    }


def decision_endpoint(base_url: str) -> str:
    return base_url.rstrip("/") + "/systemone"


def extract(data: dict) -> tuple[str, float, dict[str, float]]:
    """取出 choice / confidence / probabilities，并做基本校验。"""
    if not isinstance(data, dict):
        raise ProbeError(f"响应不是 JSON 对象: {type(data).__name__}")
    answer = (data.get("answers") or {}).get("decision")
    if not isinstance(answer, dict):
        raise ProbeError("响应缺少 answers.decision")
    if answer.get("type") != "choice":
        raise ProbeError(f"answers.decision.type={answer.get('type')!r}，期望 choice")

    choice = answer.get("choice")
    if choice not in MODES:
        raise ProbeError(f"返回了未知决策: {choice!r}")

    confidence = answer.get("confidence")
    if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise ProbeError(f"confidence 非法: {confidence!r}")

    raw_probs = answer.get("probabilities")
    if not isinstance(raw_probs, dict) or set(raw_probs) != set(MODES):
        raise ProbeError(f"probabilities 的 key 与三个决策不一致: {raw_probs!r}")
    probabilities = {mode: float(raw_probs[mode]) for mode in MODES}
    total = sum(probabilities.values())
    if abs(total - 1) > 1e-3:
        raise ProbeError(f"probabilities 之和为 {total:.6f}，不是 1")

    return choice, float(confidence), probabilities


def run(model: str, text: str, base_url: str, key: str, timeout: float) -> dict:
    payload = build_payload(model, text)
    data = http_json(
        decision_endpoint(base_url),
        {"Authorization": f"Bearer {key}", "Accept": "application/json"},
        payload,
        timeout=timeout,
    )
    choice, confidence, probabilities = extract(data)
    return {
        "input": text,
        "decision": choice,
        "confidence": confidence,
        "probabilities": probabilities,
        "model": data.get("model", model),
        "request_id": data.get("request_id"),
        "usage": data.get("usage") or {},
        "latency_ms": data.get("latency_ms"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="用 decision-model 判断任务该走哪条执行路径",
    )
    parser.add_argument("text", nargs="?", help="任务文本；省略时从 stdin 读取")
    parser.add_argument("--quiet", action="store_true", help="只输出决策名")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"模型名，默认 {DEFAULT_MODEL}")
    parser.add_argument(
        "--workspace",
        default=os.environ.get("DASHSCOPE_WORKSPACE_ID", ""),
        help="官方百炼业务空间 ID；不填则走共享入口 maas.qianwenaiapi.com",
    )
    parser.add_argument("--base-url", help="覆盖 compatible-mode base URL")
    parser.add_argument("--timeout", type=float, default=60.0, help="请求超时秒数")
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

    try:
        cfg = load_provider(ALIYUN_DIR)
        key, _ = load_api_key(cfg, ALIYUN_DIR)
        if args.base_url:
            base = args.base_url
        elif args.workspace:
            base = OFFICIAL_BASE.format(workspace=args.workspace)
        else:
            base = SHARED_BASE
        result = run(args.model, text, base, key, args.timeout)
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"❌ 网络错误: {e}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps({"provider": "aliyun", "endpoint": decision_endpoint(base), **result, "ok": True},
                         ensure_ascii=False, indent=2))
        return 0

    if args.quiet:
        print(result["decision"])
        return 0

    probabilities = result["probabilities"]
    print(f"输入: {text}")
    print(f"决策: {result['decision']}")
    print(f"置信度: {result['confidence']:.4f}")
    print("概率:")
    for mode in MODES:
        marker = "←" if mode == result["decision"] else " "
        print(f"  {mode:<22} {probabilities[mode]:.4f} {marker}")
    usage = result["usage"]
    print(f"延迟: {result['latency_ms']} ms, input_tokens: {usage.get('input_tokens')}")
    if result["confidence"] < 0.5:
        print("warn: 置信度低于 0.5，建议人工复核", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
