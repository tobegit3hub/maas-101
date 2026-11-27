# deepseek

DeepSeek 官方 API 接入目录（遵循 [design.md](../design.md) 的“一个供应商一个目录”约定）。

## 文件

| 文件 | 说明 |
| --- | --- |
| `.apikey` | 真实凭证，权限 `600`，已被 `.gitignore` 的 `**/.apikey` 忽略，**永不入库** |
| `provider.json` | endpoint、支持协议与默认模型 |
| `test_api.py` | 探针入口，逻辑复用根目录 [probe.py](../probe.py) |

## 用法

```bash
cd deepseek
python3 test_api.py                  # 列模型 + 最小对话冒烟测试
python3 test_api.py --models         # 只列模型
python3 test_api.py --model deepseek-v4-pro --prompt "你好"
```

凭证读取顺序：环境变量 `DEEPSEEK_API_KEY` → 同目录 `.apikey`。
Endpoint 默认 `https://api.deepseek.com/v1`，可用 `--base-url` 或 `DEEPSEEK_BASE_URL` 覆盖。

## 已验证

- Endpoint：`https://api.deepseek.com/v1`
- 模型：`deepseek-flash`、`deepseek-v4-pro`
- 冒烟结果：`deepseek-flash` 正常返回，`usage` 正常计费

> 注意：`.apikey` 里是明文真实 key。如需重新发放或共用机器，请直接替换该文件内容，勿提交到 Git。
