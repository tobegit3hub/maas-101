#!/usr/bin/env python3
"""aliyun decision-model 测试：一次请求覆盖 choice / noul / score 三种决策类型。

decision-model 走 TypeSafe System One 协议（POST /compatible-mode/v1/systemone），
不生成文本，一次前向返回选项、概率分布、置信度和 token 用量。

用法:
    python3 aliyun/test_decision.py
    python3 aliyun/test_decision.py --state "这段评论是否在索要退款？"
    python3 aliyun/test_decision.py --image https://example.com/ticket.png
    python3 aliyun/test_decision.py --json
    python3 aliyun/test_decision.py --workspace llm-xxx   # 官方百炼业务空间域名

端点默认用共享入口 maas.qianwenaiapi.com；官方百炼要业务空间专属域名。
凭证读取顺序：环境变量 ALIYUN_API_KEY → 同目录 .apikey。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PROVIDER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROVIDER_DIR.parent))

from probe import ProbeError, http_json, load_api_key, load_provider, mask  # noqa: E402

DEFAULT_MODEL = "decision-model"
SHARED_BASE = "https://maas.qianwenaiapi.com/compatible-mode/v1"
OFFICIAL_BASE = "https://{workspace}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"

DEFAULT_STATE = {
    "ticket_id": "T-1001",
    "content": "订单支付后超过 24 小时仍未到账，用户无法继续使用核心服务，要求立即处理。",
}

DEFAULT_QUESTIONS = {
    "department": {
        "type": "choice",
        "instructions": "应该由哪个团队处理？",
        "criteria": {
            "billing": "支付、退款和账单问题",
            "technical": "产品故障和集成问题",
            "other": "其他或无法判断",
        },
    },
    "escalate": {
        "type": "noul",
        "instructions": "是否需要立即通知值班人员？",
    },
    "severity": {
        "type": "score",
        "instructions": "这个问题有多严重？",
        "criteria": [
            "轻微问题，不影响功能",
            "部分功能受影响，但存在替代方案",
            "核心功能不可用，没有替代方案",
            "造成严重业务或安全影响",
        ],
    },
}


def decision_endpoint(base_url: str) -> str:
    return base_url.rstrip("/") + "/systemone"


def build_payload(model: str, state, image: str | None) -> dict:
    payload = {"model": model, "state": state, "questions": DEFAULT_QUESTIONS}
    if image:
        payload["image"] = {"url": image}
    return payload


def validate(questions: dict, data: dict) -> list[str]:
    """检查答案完整性与概率合法性，返回人类可读的检查项。"""
    problems: list[str] = []
    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise ProbeError("响应缺少 answers 对象")
    missing = set(questions) - set(answers)
    extra = set(answers) - set(questions)
    if missing:
        problems.append(f"缺少答案: {', '.join(sorted(missing))}")
    if extra:
        problems.append(f"多出未知答案: {', '.join(sorted(extra))}")

    checks: list[str] = []
    for qid, question in questions.items():
        answer = answers.get(qid)
        if not isinstance(answer, dict):
            problems.append(f"{qid}: 答案不是对象")
            continue
        kind = question["type"]
        if answer.get("type") != kind:
            problems.append(f"{qid}: type={answer.get('type')}，期望 {kind}")
            continue
        probs = answer.get("probabilities")
        if kind in ("choice", "score"):
            confidence = answer.get("confidence")
            if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                problems.append(f"{qid}: confidence 缺失或越界: {confidence!r}")
            if not isinstance(probs, dict) or not probs:
                problems.append(f"{qid}: probabilities 缺失")
            else:
                total = sum(probs.values())
                if abs(total - 1) > 1e-3:
                    problems.append(f"{qid}: probabilities 之和为 {total:.6f}，不是 1")
        if kind == "choice":
            options = set(question["criteria"])
            if answer.get("choice") not in options:
                problems.append(f"{qid}: choice={answer.get('choice')!r} 不在选项中")
            if isinstance(probs, dict) and set(probs) != options:
                problems.append(f"{qid}: probabilities 的 key 与 criteria 不一致")
            if isinstance(confidence, (int, float)):
                checks.append(f"{qid}: choice={answer.get('choice')} confidence={confidence:.4f}")
        elif kind == "noul":
            value = answer.get("noul")
            if not isinstance(value, (int, float)) or not 0 <= value <= 1:
                problems.append(f"{qid}: noul={value!r} 不是 0–1 的概率")
            else:
                checks.append(f"{qid}: P(yes)={value:.4f}")
        elif kind == "score":
            levels = question["criteria"]
            value = answer.get("score")
            if not isinstance(value, (int, float)) or not 0 <= value <= len(levels) - 1:
                problems.append(f"{qid}: score={value!r} 超出 0–{len(levels) - 1}")
            legend = answer.get("legend")
            if not isinstance(legend, dict) or len(legend) != len(levels):
                problems.append(f"{qid}: legend 缺失或等级数不符")
            if isinstance(value, (int, float)) and 0 <= value <= len(levels) - 1:
                checks.append(f"{qid}: score={value:.2f}/{len(levels) - 1}")
    if problems:
        raise ProbeError("响应校验失败:\n- " + "\n- ".join(problems))
    return checks


def describe(qid: str, question: dict, answer: dict) -> None:
    kind = question["type"]
    if kind == "choice":
        print(f"[{qid}] choice={answer['choice']}  confidence={answer['confidence']:.4f}")
        for name, prob in answer["probabilities"].items():
            print(f"  {name:<12} {prob:.4f}  {question['criteria'].get(name, '')}")
    elif kind == "noul":
        print(f"[{qid}] noul  P(yes)={answer['noul']:.4f}  P(no)={1 - answer['noul']:.4f}")
    else:
        print(f"[{qid}] score={answer['score']:.2f}  confidence={answer['confidence']:.4f}")
        legend = answer.get("legend", {})
        for idx, label in legend.items():
            print(f"  {idx}  {label}  {answer['probabilities'].get(idx, 0):.4f}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="aliyun decision-model 测试")
    parser.add_argument("--state", help="自定义业务文本；默认工单分流示例")
    parser.add_argument("--image", help="附加一张对全部问题可见的图片 URL 或 data URL")
    parser.add_argument("--workspace", default=os.environ.get("DASHSCOPE_WORKSPACE_ID", ""),
                        help="官方百炼业务空间 ID；不填则走共享入口 maas.qianwenaiapi.com")
    parser.add_argument("--base-url", help="覆盖 compatible-mode base URL")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"模型名，默认 {DEFAULT_MODEL}")
    parser.add_argument("--timeout", type=float, default=60.0, help="请求超时秒数")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 结果")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    say = (lambda *a, **k: None) if args.json else (lambda *a, **k: print(*a, **k, file=sys.stderr))

    try:
        cfg = load_provider(PROVIDER_DIR)
        key, key_source = load_api_key(cfg, PROVIDER_DIR)
        if args.base_url:
            base = args.base_url
        elif args.workspace:
            base = OFFICIAL_BASE.format(workspace=args.workspace)
        else:
            base = SHARED_BASE
        url = decision_endpoint(base)
        payload = build_payload(args.model, args.state or DEFAULT_STATE, args.image)
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2

    say("provider: aliyun")
    say(f"endpoint: {url}")
    say(f"api key : {mask(key)} ({key_source})")
    say(f"model   : {args.model}")

    try:
        data = http_json(
            url,
            {"Authorization": f"Bearer {key}", "Accept": "application/json"},
            payload,
            timeout=args.timeout,
        )
        if not isinstance(data, dict):
            raise ProbeError(f"响应不是 JSON 对象: {type(data).__name__}")
        if data.get("model") and data["model"] != args.model:
            say(f"warn: 模型回显为 {data['model']}，请求的是 {args.model}")
        checks = validate(DEFAULT_QUESTIONS, data)
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError) as e:
        print(f"❌ 响应格式异常: {e}", file=sys.stderr)
        return 1

    latency = data.get("latency_ms")
    usage = data.get("usage") or {}
    if not args.json:
        say(f"latency : {latency} ms, input_tokens: {usage.get('input_tokens')}")
        print()
        for qid, question in DEFAULT_QUESTIONS.items():
            describe(qid, question, data["answers"][qid])
            print()
        print("✅ decision-model 可用")

    if args.json:
        result = {
            "provider": "aliyun",
            "endpoint": url,
            "model": data.get("model", args.model),
            "request_id": data.get("request_id"),
            "answers": data.get("answers"),
            "usage": usage,
            "latency_ms": latency,
            "checks": checks,
            "ok": True,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
