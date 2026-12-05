# maas-101

**中文** | [English](README.md) | [日本語](README-ja.md)

面向所有 MaaS（Model-as-a-Service）供应商的**统一接入测试台**：一个供应商一个目录，凭证就地保存为 `.apikey`（永不入库），用通用的 OpenAI / Anthropic 协议探针快速验证“这把 key 能不能用、这个模型支持什么”，并输出可对比的能力矩阵。

## 目录结构

```
maas-101/
├── probe.py              # 通用探针（仅标准库），所有 provider 共用
└── deepseek/             # 一个 provider 一个目录
    ├── .apikey           # 真实凭证，600 权限，被 .gitignore 忽略
    ├── provider.json     # base_url / protocols / 默认模型
    ├── test_api.py       # 探针入口，调用根目录 probe.py
    └── README.md         # 该 provider 的备注与验证记录
```

| 文件 | 是否入库 | 权限 | 说明 |
| --- | --- | --- | --- |
| `.apikey` | ❌ **永不入库** | `600` | 单个 token，不带 `Bearer` 前缀、不含引号；读取时会 `strip()` |
| `provider.json` | ✅ | `644` | 声明式配置，见下 |
| `test_api.py` | ✅ | `644` | 极简入口，**不要**在这里写 provider 特例 |
| `README.md` | ✅ | `644` | endpoint、默认模型、验证记录、已知坑 |

原则：**provider 目录只放配置与文档，所有探针逻辑集中在根目录 `probe.py`**；该供应商专属的能力脚本（如 [agnes 的文生图](agnes/text2image.py)）可以放在自己的目录里，共享的配置、凭证与 HTTP 逻辑仍从 `probe.py` 复用。

## 新增 provider

新增一个 provider 只有四步：建目录写凭证 → 写 `provider.json` → 复制探针入口 → 跑通验证。下面以 `deepseek` 为例。

### 1. 建目录与凭证

```bash
PROVIDER=deepseek
mkdir -p "$PROVIDER"
printf '%s' '<key>' > "$PROVIDER/.apikey"
chmod 600 "$PROVIDER/.apikey"
```

凭证读取顺序：环境变量 `<NAME>_API_KEY` → `provider.json` 的 `key_rc` 所指 shell 配置（如 `~/.zshrc` 里的 `export KIMI_API_KEY=...`） → 同目录 `.apikey`。变量名由目录名大写、`-` 转 `_` 推导，如 `deepseek` → `DEEPSEEK_API_KEY`；也可在 `provider.json` 里用 `env` 字段覆盖。

`key_rc` 让凭证留在你已有的 shell 配置里，provider 目录不再出现 `.apikey`（[kimi](kimi/README.md) 就是这么接的）。

`.apikey` 是明文真实凭证，靠 `.gitignore` 的 `**/.apikey` 规则排除，提交前用 `git status` 确认它没被暂存；屏幕输出由 `probe.py` 统一脱敏（`sk-xxx...abcd`）。轮换凭证只需覆盖文件内容，无需改代码。

### 2. 写 `provider.json`

先探测真实 endpoint：

```bash
curl -H "Authorization: Bearer <key>" https://api.deepseek.com/v1/models
```

返回 404 或控制台 HTML 都说明路径不对，**base_url 必须落在 `/v1`**；再从模型列表的 `supported_endpoint_types` 判断协议。

| 字段 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| `name` | ✅ | — | provider 标识，与目录名一致 |
| `base_url` | ✅ | — | **含 `/v1`** 的协议根地址；探针直接拼接 `/models`、`/chat/completions`、`/messages`，不要以 `/` 结尾 |
| `protocols` | ⬜ | `["openai"]` | 支持 `openai`、`anthropic`；不带 `--protocol` 时按此顺序全部执行 |
| `default_models` | ⬜ | `{}` | 按协议给冒烟模型，按协议各挑一个便宜、稳定的 |
| `env` | ⬜ | `<NAME>_API_KEY` | 覆盖凭证环境变量名 |
| `key_rc` | ⬜ | — | 从 shell 配置文件（如 `~/.zshrc`）里的 `export <ENV>=...` 读 key，凭证就不必落在 provider 目录 |

`deepseek` 实例（[provider.json](deepseek/provider.json)）：

```json
{
  "name": "deepseek",
  "base_url": "https://api.deepseek.com/v1",
  "protocols": ["openai"],
  "default_models": {
    "openai": "deepseek-flash"
  }
}
```

### 3. 写 `test_api.py`

内容与 [deepseek/test_api.py](deepseek/test_api.py) 完全一致，新 provider 只需改 docstring 里的目录名：

```python
#!/usr/bin/env python3
"""deepseek provider 探针入口；实现见仓库根目录 probe.py。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from probe import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).resolve().parent))
```

### 4. 验证与使用

```bash
python3 deepseek/test_api.py                  # 列模型 + 按 protocols 冒烟
python3 deepseek/test_api.py --protocol both  # 跑全部声明的协议
python3 deepseek/test_api.py --models         # 只列模型
python3 deepseek/test_api.py --model deepseek-v4-pro --prompt "你好"
python3 deepseek/test_api.py --json           # 只输出 JSON（用于能力矩阵）
python3 probe.py deepseek [同上参数]           # 根目录等价写法
```

三项都要通过：`--models` 返回模型 ID 列表（不是 HTML、不是 404）、声明的协议全部 ok、`--json` 可被 `json.load` 解析且 `ok: true`。

探针约定：

- 模型列表统一走 OpenAI 风格的 `GET {base_url}/models`（Anthropic 协议也先试它），失败只告警不中断。
- 鉴权：OpenAI 用 `Authorization: Bearer`；Anthropic 用 `x-api-key` + `anthropic-version: 2023-06-01`。
- 网络层错误（TLS 中断、超时）自动重试一次；HTTP 错误不重试并回显响应体前 1200 字符。
- 退出码：`0` 全部通过、`1` 有检查失败、`2` 配置或凭证问题。
- `--models --json` 只返回模型列表，此时 `ok` 表示列表是否取到，`checks` 为空数组。

`--json` 输出（key 已脱敏，可直接入库/汇总）：

```json
{
  "provider": "deepseek",
  "base_url": "https://api.deepseek.com/v1",
  "api_key": "sk-xxx...abcd",
  "key_source": "/path/to/deepseek/.apikey",
  "models": ["deepseek-flash", "deepseek-v4-pro"],
  "checks": [
    {
      "protocol": "openai",
      "requested_model": "deepseek-flash",
      "served_model": "deepseek-flash",
      "content": "可用",
      "usage": {"prompt_tokens": 35, "completion_tokens": 23, "total_tokens": 58},
      "ok": true
    }
  ],
  "ok": true
}
```
