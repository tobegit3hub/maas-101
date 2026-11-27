#!/usr/bin/env python3
"""DeepSeek API 连通性探针（标准库实现，无需安装依赖）。

用法:
    python3 test_api.py                 # 列出模型 + 一次最小对话
    python3 test_api.py --models        # 只列出模型
    python3 test_api.py --model deepseek-reasoner --prompt "你好，介绍一下你自己"

凭证读取顺序:
    1. 环境变量 DEEPSEEK_API_KEY
    2. 本脚本同目录下的 .apikey 文件
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
HERE = Path(__file__).resolve().parent


def load_api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    key_file = HERE / ".apikey"
    if not key_file.exists():
        sys.exit(f"未找到凭证: 请设置 DEEPSEEK_API_KEY 或创建 {key_file}")
    key = key_file.read_text(encoding="utf-8").strip()
    if not key:
        sys.exit(f"凭证文件为空: {key_file}")
    return key


def mask(key: str) -> str:
    return key[:6] + "..." + key[-4:] if len(key) > 12 else "***"


def request_json(url: str, key: str, payload: dict | None = None, timeout: float = 60.0):
    data = None
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        sys.exit(f"HTTP {e.code} {e.reason}\n{body}")
    except urllib.error.URLError as e:
        sys.exit(f"网络错误: {e.reason}（可检查网络/代理，或用 --base-url 指定 endpoint）")


def list_models(base_url: str, key: str) -> list[str]:
    data = request_json(f"{base_url}/models", key)
    models = [m.get("id", "?") for m in data.get("data", [])]
    print(f"[models] {len(models)} 个可用模型:")
    for m in models:
        print(f"  - {m}")
    return models


def chat(base_url: str, key: str, model: str, prompt: str, timeout: float) -> None:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }
    data = request_json(f"{base_url}/chat/completions", key, payload, timeout=timeout)
    choice = data.get("choices", [{}])[0]
    content = choice.get("message", {}).get("content", "")
    usage = data.get("usage", {})
    print(f"[chat] model={data.get('model', model)}")
    print(f"[chat] 回复: {content.strip()}")
    print(f"[chat] usage: {json.dumps(usage, ensure_ascii=False)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="DeepSeek API 简单探针")
    parser.add_argument("--base-url", default=os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--prompt", default="只回复两个字：可用")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--models", action="store_true", help="只列出模型，不做对话")
    args = parser.parse_args()

    key = load_api_key()
    base_url = args.base_url.rstrip("/")
    print(f"endpoint: {base_url}")
    print(f"api key : {mask(key)}")

    models = list_models(base_url, key)
    if args.models:
        return 0

    model = args.model
    if models and model not in models:
        print(f"[warn] {model} 不在模型列表中，仍尝试调用")

    chat(base_url, key, model, args.prompt, args.timeout)
    print("\n✅ API 可用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
