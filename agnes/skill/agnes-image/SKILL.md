---
name: agnes-image
description: 用 Agnes AI 图像模型把自然语言提示词生成图片并保存到本地。当用户说「画一张/生成图片/出图/文生图/做张海报、插画、封面、概念图」，或要验证 agnes 的文生图能力时使用。
whenToUse: 用户想用自然语言直接生成图片并拿到本地文件；也用于测试 agnes-image-2.5-flash 是否可用、出图效果与尺寸档位。
---

# agnes-image

用仓库里的 `agnes/text2image.py` 调 Agnes 图像模型（默认 `agnes-image-2.5-flash`），
把结果保存成用户工作目录下的图片文件，并把绝对路径交回用户。

## 1. 定位脚本

本 skill 的 Base directory 通常指向 `maas-101/agnes/skill/agnes-image`
（安装时软链到 `~/.dsh/skills/agnes-image`）。脚本路径按顺序找：

1. `<base>/scripts/text2image.py`
2. 回退：`~/code/tobe/maas-101/agnes/text2image.py`

执行前用 `test -f` 确认。

## 2. 生成

```bash
python3 <脚本> "<提示词>" --json
python3 <脚本> "<提示词>" --size 2K --ratio 16:9 --out ./pics --json
python3 <脚本> "<提示词>" --n 2 --out ./pics --json
```

| 选项 | 默认 | 说明 |
| --- | --- | --- |
| `--size` | `1K` | 输出档位 `1K` / `2K` / `3K` / `4K` |
| `--ratio` | `1:1` | `1:1` `3:4` `4:3` `16:9` `9:16` `2:3` `3:2` `21:9` |
| `--n` | `1` | 张数 1-4，顺序请求，越多越慢 |
| `--out` | `./agnes-images/` | 目录，或单张图的文件路径 |
| `--model` | 读 `provider.json` | 默认 `agnes-image-2.5-flash` |
| `--timeout` | `300` | 秒；4K 或网络慢时调大 |
| `--json` | 关 | 只输出 JSON，方便解析 |

提示词直接用用户原话，可补充风格/构图/光线；中文提示词可用。

凭证：环境变量 `AGNES_API_KEY` 优先，否则读 `agnes/.apikey`。
调用时不要把 key 拼进命令或回复。

## 3. 交付

- 退出码 `0` 表示成功；stdout 每行一个绝对路径；`--json` 的 `files[].path` 是路径。
- 回复用户时给出绝对路径；需要预览时用 `![提示词](绝对路径)` 插入图片。
- 不要把整段 JSON 或 base64 回给用户。

## 4. 排错

| 现象 | 处理 |
| --- | --- |
| `401` / `Invalid token` | key 与站点不匹配；`sk-` key 绑定 `api.agnes-ai.cn`，换站需重新取 key |
| 超时 | `--timeout 600` 重试；4K 最慢 |
| 退出码 `2` | 凭证或配置问题：检查 `agnes/.apikey` 与 `agnes/provider.json` |
| 图片打不开 | 脚本按文件头写扩展名；确认路径来自 `files[].path`，不要手改后缀 |

仅支持文生图。图生图/多图合成请用 `agnes-image` 插件 CLI（`bin/agnes-image.mjs -i`），
本 skill 不覆盖。
