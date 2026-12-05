# sudocode-cn

sudocode 国内站（`aisudocode.cn`）接入目录，遵循 [design.md](../design.md) 的“一个供应商一个目录”约定。

## 文件

| 文件 | 说明 |
| --- | --- |
| `.apikey` | 真实凭证，权限 `600`，已被 `.gitignore` 的 `**/.apikey` 忽略，**永不入库** |
| `provider.json` | endpoint、支持协议与默认模型 |
| `test_api.py` | 探针入口，逻辑复用根目录 [probe.py](../probe.py) |

## 用法

```bash
cd sudocode-cn
python3 test_api.py                        # 列模型 + 默认协议冒烟
python3 test_api.py --protocol both        # OpenAI + Anthropic 双协议
python3 test_api.py --models               # 只列模型
python3 test_api.py --model GLM-5.3 --prompt "你好"
python3 test_api.py --json                 # 机器可读结果
```

凭证读取顺序：环境变量 `SUDOCODE_CN_API_KEY` → 同目录 `.apikey`。
Endpoint 默认 `https://aisudocode.cn/v1`，可用 `--base-url` 覆盖。

## 已验证

- OpenAI 协议：`POST /v1/chat/completions`，`deepseek-v4-flash`（实际路由到 `deepseek-v4-1-flash-261017`）正常返回。
- Anthropic 协议：`POST /v1/messages` + `x-api-key`，`Kimi-K2.6` 正常返回（响应含 thinking 块，探针只取 text）。
- 模型列表：`GET /v1/models` 返回 14 个模型（GLM / DeepSeek / Kimi / MiniMax）。
- 注意：根路径 `/models` 返回的是控制台 HTML（200），base_url 必须带 `/v1`。

## 与 [sudocode](../sudocode/) 的关系

同一家的国内/国际站，模型集合较小（14 vs 58），但协议与鉴权方式一致。两份凭证各自独立，请勿混用。
