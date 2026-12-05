# kimi

Kimi Code（`api.kimi.com`）接入目录，遵循 [design.md](../design.md) 的“一个供应商一个目录”约定。

凭证不落盘在本目录：`provider.json` 的 `key_rc` 指向 `~/.zshrc`，探针从里面的 `export KIMI_API_KEY=...` 行读取。

## 文件

| 文件 | 说明 |
| --- | --- |
| `provider.json` | endpoint、支持协议、默认模型，以及 `key_rc`（凭证来源） |
| `test_api.py` | 探针入口，逻辑复用根目录 [probe.py](../probe.py) |
| `README.md` | 本文件 |

本目录**没有** `.apikey`。凭证读取顺序：环境变量 `KIMI_API_KEY` → `~/.zshrc` 的 `export KIMI_API_KEY=...` → 同目录 `.apikey`（当前不存在，仅作兜底）。轮换凭证只需改 `~/.zshrc`，无需改代码；屏幕输出中的 key 由 `probe.py` 脱敏（`sk-xxx...abcd`）。

## 用法

```bash
cd kimi
python3 test_api.py                        # 列模型 + OpenAI / Anthropic 双协议冒烟
python3 test_api.py --protocol anthropic   # 只跑 Anthropic 协议
python3 test_api.py --models               # 只列模型
python3 test_api.py --model k3.1-pro --prompt "你好"
python3 test_api.py --json                 # 机器可读结果
```

Endpoint 默认 `https://api.kimi.com/coding/v1`，可用 `--base-url` 覆盖。

## 已验证

- 模型列表：`GET /coding/v1/models` 返回 6 个模型 —— `kimi-for-coding`、`kimi-for-coding-highspeed`、`k3`、`k3-256k`、`k3.1-pro`、`k3.1-pro-highspeed`。Anthropic 与 OpenAI 两种鉴权头都能取到。
- 鉴权：OpenAI 用 `Authorization: Bearer`，Anthropic 用 `x-api-key` + `anthropic-version: 2023-06-01`；两种方式 key 都被接受（`/models` 200）。
- 对话：`POST /coding/v1/chat/completions` 与 `POST /coding/v1/messages` 均返回 `HTTP 403 permission_error`：

  > Your current subscription does not have access to Kimi Code right now. Upgrade your plan to keep coding with Kimi Code: https://www.kimi.com/code/#pricing

  即 **key 有效、订阅（Kimi Code 套餐）当前不可用**，不是探针配置问题；套餐恢复后无需改代码即可复测。

## 已知坑

- base_url 必须落在 `/coding/v1`：`https://api.kimi.com/coding` 与 `https://api.kimi.com/v1` 都 404（后者返回 nginx 的 HTML 页面）。
- 同一个 key 也能用在 Claude Code 里：`ANTHROPIC_BASE_URL=https://api.kimi.com/coding/` + `ANTHROPIC_API_KEY=<key>`（`~/.zshrc` 里已有注释掉的同款写法）。探针的 base_url 相当于在这条根地址后补上 `/v1`。
- 套餐按订阅计费，额度与限流看控制台；模型名带点数（`k3.1-pro`），命令行传参时注意引号不是必需的但别写成 `k3` 的笔误。
