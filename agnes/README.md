# agnes

Agnes AI 接入目录（遵循 [design.md](../design.md) 的“一个供应商一个目录”约定）。

## 文件

| 文件 | 说明 |
| --- | --- |
| `.apikey` | 真实凭证，权限 `600`，已被 `.gitignore` 的 `**/.apikey` 忽略，**永不入库** |
| `provider.json` | endpoint、支持协议与默认模型（含 `default_models.image`） |
| `test_api.py` | 探针入口，逻辑复用根目录 [probe.py](../probe.py) |
| `text2image.py` | 文生图脚本：提示词 → 图片落盘，复用 `probe.py` 的配置与凭证读取 |
| `skill/agnes-image/` | 可安装的 DSH Skill，教 Agent 用自然语言调上面的脚本 |

## 用法

```bash
cd agnes
python3 test_api.py                        # 列模型 + 默认协议冒烟
python3 test_api.py --protocol both        # OpenAI + Anthropic 双协议
python3 test_api.py --models               # 只列模型
python3 test_api.py --model agnes-2.5-pro --prompt "你好"
python3 test_api.py --json                 # 机器可读结果
```

凭证读取顺序：环境变量 `AGNES_API_KEY` → 同目录 `.apikey`。
Endpoint 默认 `https://api.agnes-ai.cn/v1`，可用 `--base-url` 覆盖。

## 文生图

```bash
python3 text2image.py "日出时分薄雾峡谷上方的发光浮空城市，电影级写实"          # 默认 1K 1:1，存到 ./agnes-images/
python3 text2image.py "极简产品图" --size 2K --ratio 16:9 --out ./pics        # 指定档位/宽高比/目录
python3 text2image.py "赛博朋克猫" --n 2 --out ./pics --json                  # 两张 + 机器可读
python3 text2image.py "海报草稿" --out hero.png                               # 单张写入指定文件
```

- stdout 只打印保存成功的绝对路径（每行一个），诊断信息走 stderr，便于 `$(...)` 取用。
- 默认模型 `agnes-image-2.5-flash`（来自 `provider.json` 的 `default_models.image`），可用 `--model` 换成 `agnes-image-2.1-flash`。
- `--size` 取 `1K` / `2K` / `3K` / `4K`，配合 `--ratio`（`1:1`…`21:9`）；1K 1:1 实际 1024×1024，2K 16:9 实际 2624×1472。
- 优先拿 URL 下载；下载失败自动改用 `return_base64` 重试一次。
- 退出码与探针一致：`0` 成功、`1` 生成/下载失败、`2` 凭证或配置问题。

## Skill 安装

```bash
# 安装（用户级，所有会话可见）
mkdir -p ~/.dsh/skills
ln -sfn "$PWD/skill/agnes-image" ~/.dsh/skills/agnes-image

# 验证：DSH 会话里应出现 agnes-image skill，可直接说“画一张……”
# 卸载
rm ~/.dsh/skills/agnes-image
```

`skill/agnes-image/scripts/text2image.py` 是指向 `../text2image.py` 的相对软链，所以改脚本不用重装 skill；移动仓库后需重新软链。

## 已验证

- 模型列表：`GET /v1/models` 返回 12 个模型（`agnes-2.5-*` / `agnes-3.0-*` / 图像 / 视频 / systemone）。
- OpenAI 协议：`POST /v1/chat/completions`，`agnes-2.5-flash` 正常返回 `可用`，`usage` 正常计数。
- Anthropic 协议：`POST /v1/messages` + `x-api-key`，`agnes-2.5-flash` 正常返回 `可用`。
- 该 `sk-` key 绑定 `.cn` 端点：`apihub.agnes-ai.com` 的 `/v1/models` 虽返回 200（公开列表），但 `chat/completions` 返回 `401 Invalid token`，切换站点需到对应平台重新取 key。
- 文生图：`POST /v1/images/generations` 正常返回 `data[0].url` 与 `task_id`；`return_base64: true` 时返回 `b64_json`，两种都能落盘。
- Skill：软链到 `~/.dsh/skills/agnes-image` 后 `agnes-image` 出现在会话 skill 目录，加载正常，经软链执行脚本出图成功。

## 注意

- 模型列表中的 `supported_endpoint_types` 只声明了 `openai` / `systemone`，但 `/v1/messages` 实际可用，故 `protocols` 同时声明了 `anthropic`。
- 文本探针不覆盖图像/视频模型；文生图用 `text2image.py`，图生图与多图合成不在这里做（可用已安装的 `@local/agnes-image` 插件 CLI）。
- `agnes-image-2.5-flash` 当前免费额度，`--n` 别开太大；生成的图片默认落在 `./agnes-images/`，已加入 `.gitignore`。
