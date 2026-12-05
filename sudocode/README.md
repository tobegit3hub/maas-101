# sudocode

sudocode 聚合网关接入目录（遵循 [design.md](../design.md) 的“一个供应商一个目录”约定）。

## 文件

| 文件 | 说明 |
| --- | --- |
| `.apikey` | 真实凭证，权限 `600`，已被 `.gitignore` 的 `**/.apikey` 忽略，**永不入库** |
| `provider.json` | endpoint、支持协议与默认模型 |
| `test_api.py` | 探针入口，逻辑复用根目录 [probe.py](../probe.py) |

## 用法

```bash
cd sudocode
python3 test_api.py                        # 列模型 + 默认协议冒烟
python3 test_api.py --protocol both        # OpenAI + Anthropic 双协议
python3 test_api.py --models               # 只列模型
python3 test_api.py --model gpt-6.2-sol --prompt "你好"
python3 test_api.py --json                 # 机器可读结果
```

凭证读取顺序：环境变量 `SUDOCODE_API_KEY` → 同目录 `.apikey`。
Endpoint 默认 `https://sudocode.us/v1`，可用 `--base-url` 覆盖。

## 已验证

- OpenAI 协议：`POST /v1/chat/completions`，`deepseek-v4-flash`（实际路由到 `deepseek-v4-1-flash-261017`）正常返回。
- Anthropic 协议：`POST /v1/messages` + `x-api-key`，`claude-haiku-4-5-20251001` 正常返回。
- 模型列表：`GET /v1/models` 返回 58 个模型（Claude / GPT / Gemini / Grok / GLM / Kimi / DeepSeek / 图像模型）。
- 注意：根路径 `/models` 会 404，base_url 必须带 `/v1`；`/api/v1/*` 在部分地区返回 451。

> 聚合网关偶发 TLS 中断，探针已内置一次网络层重试。
