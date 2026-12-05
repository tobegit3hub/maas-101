#!/usr/bin/env python3
"""maas-101 通用 MaaS 探针（仅标准库）。

用法:
    python3 probe.py sudocode                 # 列出模型 + 冒烟对话
    python3 probe.py sudocode --models        # 只列模型
    python3 probe.py sudocode --protocol both # OpenAI + Anthropic 双协议冒烟
    python3 probe.py sudocode --json          # 输出机器可读结果（用于能力矩阵）

每个 provider 目录约定包含:
    .apikey       真实凭证（600 权限，被 .gitignore 忽略）
    provider.json 元数据：base_url / protocols / default_models / env / key_rc

凭证读取顺序：环境变量 <NAME>_API_KEY（如 SUDOCODE_API_KEY） → provider.json 的
key_rc 所指 shell 配置（如 ~/.zshrc 里的 export KIMI_API_KEY=...） → 同目录 .apikey。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ANTHROPIC_VERSION = "2023-06-01"


class ProbeError(Exception):
    """探针失败，消息面向人类。"""


# ---------------------------------------------------------------- 配置与凭证


def load_provider(provider_dir: Path) -> dict:
    cfg_path = provider_dir / "provider.json"
    if not cfg_path.exists():
        raise ProbeError(f"缺少配置文件: {cfg_path}")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not cfg.get("base_url"):
        raise ProbeError(f"{cfg_path} 缺少 base_url")
    cfg.setdefault("name", provider_dir.name)
    cfg.setdefault("protocols", ["openai"])
    cfg.setdefault("default_models", {})
    return cfg


def env_var_name(cfg: dict) -> str:
    return cfg.get("env") or cfg["name"].upper().replace("-", "_") + "_API_KEY"


def read_key_from_rc(rc_path: Path, env_name: str) -> str:
    """从 shell 配置（~/.zshrc 等）里解析 `export NAME=value`，返回最后一次赋值的值。"""
    if not rc_path.exists():
        raise ProbeError(f"key_rc 指向的配置文件不存在: {rc_path}")
    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(env_name)}\s*=\s*(.*?)\s*$")
    key = ""
    for line in rc_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = pattern.match(line)
        if not m:
            continue
        value = m.group(1)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = value.split("#", 1)[0].strip()
        key = value  # 与 shell 一致：后出现的赋值覆盖前面的
    return key


def load_api_key(cfg: dict, provider_dir: Path) -> tuple[str, str]:
    env_name = env_var_name(cfg)
    key = os.environ.get(env_name, "").strip()
    if key:
        return key, f"env:{env_name}"
    rc = cfg.get("key_rc")
    if rc:
        rc_path = Path(os.path.expanduser(str(rc)))
        key = read_key_from_rc(rc_path, env_name)
        if not key:
            raise ProbeError(f"{rc_path} 中没有 {env_name}=... 这一行")
        return key, f"{rc_path}:{env_name}"
    key_file = provider_dir / ".apikey"
    if not key_file.exists():
        raise ProbeError(f"未找到凭证: 请设置 {env_name} 或创建 {key_file}")
    key = key_file.read_text(encoding="utf-8").strip()
    if not key:
        raise ProbeError(f"凭证文件为空: {key_file}")
    return key, str(key_file)


def mask(key: str) -> str:
    return key[:6] + "..." + key[-4:] if len(key) > 12 else "***"


# ---------------------------------------------------------------- HTTP


def http_json(url: str, headers: dict, payload: dict | None = None, timeout: float = 60.0):
    headers = dict(headers)
    headers.setdefault("User-Agent", "maas-101-probe/1.0")
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    # 聚合网关偶发 TLS 中断，网络层错误重试一次；HTTP 错误不重试。
    for attempt in range(2):
        req = urllib.request.Request(
            url, data=data, headers=headers, method="POST" if data else "GET"
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            raise ProbeError(f"HTTP {e.code} {e.reason} @ {url}\n{body[:1200]}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            reason = getattr(e, "reason", e)
            if attempt == 0:
                time.sleep(1.0)
                continue
            raise ProbeError(f"网络错误: {reason} @ {url}") from None


# ---------------------------------------------------------------- 探针动作

OPENAI_HEADERS = lambda key: {"Authorization": f"Bearer {key}", "Accept": "application/json"}
ANTHROPIC_HEADERS = lambda key: {
    "x-api-key": key,
    "anthropic-version": ANTHROPIC_VERSION,
    "Accept": "application/json",
}


def list_models(base_url: str, key: str, timeout: float) -> list[str]:
    data = http_json(base_url.rstrip("/") + "/models", OPENAI_HEADERS(key), timeout=timeout)
    return [m.get("id", "?") for m in data.get("data", [])]


def chat_openai(base_url: str, key: str, model: str, prompt: str, timeout: float) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }
    data = http_json(base_url.rstrip("/") + "/chat/completions", OPENAI_HEADERS(key), payload, timeout)
    message = (data.get("choices") or [{}])[0].get("message", {}) or {}
    return {
        "protocol": "openai",
        "requested_model": model,
        "served_model": data.get("model", model),
        "content": (message.get("content") or "").strip(),
        "usage": data.get("usage", {}),
    }


def chat_anthropic(base_url: str, key: str, model: str, prompt: str, timeout: float) -> dict:
    payload = {
        "model": model,
        "max_tokens": 64,
        "messages": [{"role": "user", "content": prompt}],
    }
    data = http_json(base_url.rstrip("/") + "/messages", ANTHROPIC_HEADERS(key), payload, timeout)
    text = "".join(
        blk.get("text", "") for blk in data.get("content", []) if blk.get("type") == "text"
    ).strip()
    return {
        "protocol": "anthropic",
        "requested_model": model,
        "served_model": data.get("model", model),
        "content": text,
        "usage": data.get("usage", {}),
    }


CHATTERS = {"openai": chat_openai, "anthropic": chat_anthropic}


# ---------------------------------------------------------------- CLI


def build_parser(provider_dir: Path | None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="maas-101 通用 MaaS 探针")
    parser.add_argument(
        "provider",
        nargs="?",
        default=str(provider_dir) if provider_dir else None,
        help="provider 目录（含 provider.json 与 .apikey）",
    )
    parser.add_argument("--base-url", help="覆盖 provider.json 中的 base_url")
    parser.add_argument("--model", help="覆盖默认模型（单协议时生效）")
    parser.add_argument("--protocol", choices=["openai", "anthropic", "both"], help="协议，默认读配置")
    parser.add_argument("--prompt", default="只回复两个字：可用")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--models", action="store_true", help="只列出模型，不做对话")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 结果，用于能力矩阵")
    return parser


def main(provider_dir: Path | None = None, argv: list[str] | None = None) -> int:
    parser = build_parser(provider_dir)
    args = parser.parse_args(argv)

    if not args.provider:
        parser.error("请指定 provider 目录，例如: python3 probe.py sudocode")
    provider_path = Path(args.provider).resolve()
    if not provider_path.is_dir():
        parser.error(f"目录不存在: {provider_path}")

    say = (lambda *a, **k: None) if args.json else print

    try:
        cfg = load_provider(provider_path)
        key, key_source = load_api_key(cfg, provider_path)
    except ProbeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2

    base_url = (args.base_url or cfg["base_url"]).rstrip("/")
    protocols = cfg["protocols"]
    if args.protocol and args.protocol != "both":
        protocols = [args.protocol]

    result = {
        "provider": cfg["name"],
        "base_url": base_url,
        "api_key": mask(key),
        "key_source": key_source,
        "models": [],
        "checks": [],
    }

    say(f"provider: {cfg['name']}")
    say(f"endpoint: {base_url}")
    say(f"api key : {mask(key)} ({key_source})")

    # 1) 模型列表：任何协议都先试 OpenAI 风格的 /models
    models_ok = False
    try:
        models = list_models(base_url, key, args.timeout)
        result["models"] = models
        models_ok = True
        say(f"[models] {len(models)} 个可用模型:")
        for m in models:
            say(f"  - {m}")
    except ProbeError as e:
        say(f"[models] 跳过（{e}）")

    if args.models:
        result["ok"] = models_ok
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if models_ok else 1

    # 2) 对话冒烟
    failures = 0
    for protocol in protocols:
        model = args.model or cfg["default_models"].get(protocol)
        if not model:
            failures += 1
            say(f"[{protocol}] ❌ 未指定模型（provider.json 缺少 default_models.{protocol}，或用 --model）")
            continue
        if result["models"] and model not in result["models"]:
            say(f"[{protocol}] warn: {model} 不在模型列表中，仍尝试调用")
        try:
            check = CHATTERS[protocol](base_url, key, model, args.prompt, args.timeout)
            check["ok"] = True
            result["checks"].append(check)
            say(f"[{protocol}] model={check['served_model']} 回复: {check['content']}")
            say(f"[{protocol}] usage: {json.dumps(check['usage'], ensure_ascii=False)}")
        except ProbeError as e:
            failures += 1
            result["checks"].append(
                {"protocol": protocol, "requested_model": model, "ok": False, "error": str(e)}
            )
            say(f"[{protocol}] ❌ {e}")

    result["ok"] = failures == 0
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif failures == 0:
        print("\n✅ API 可用")
    else:
        print(f"\n❌ {failures} 项检查失败")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
