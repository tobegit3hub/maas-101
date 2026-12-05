# aliyun

阿里云百炼（DashScope）接入目录，遵循 [design.md](../design.md) 的“一个供应商一个目录”约定。统一走 OpenAI 兼容模式，因此只需要 `openai` 协议。

## 文件

| 文件 | 说明 |
| --- | --- |
| `.apikey` | 真实凭证，权限 `600`，已被 `.gitignore` 的 `**/.apikey` 忽略，**永不入库** |
| `provider.json` | endpoint、支持协议与默认模型 |
| `test_api.py` | 探针入口，逻辑复用根目录 [probe.py](../probe.py) |
| `live_audio.py` | `qwen-audio-3.1-live` 实时语音 demo：录音 → 双工会话 → 回复 WAV + 字幕，零依赖 |
| `test_decision.py` | `decision-model` 结构化决策测试：一次请求覆盖 choice / noul / score，并校验概率与置信度 |

## 用法

```bash
cd aliyun
python3 test_api.py                        # 列模型 + OpenAI 协议冒烟
python3 test_api.py --models               # 只列模型
python3 test_api.py --model qwen-plus --prompt "你好"
python3 test_api.py --json                 # 机器可读结果
```

凭证读取顺序：环境变量 `ALIYUN_API_KEY` → 同目录 `.apikey`。
Endpoint 默认 `https://dashscope.aliyuncs.com/compatible-mode/v1`，可用 `--base-url` 覆盖。

## 语音 demo：qwen-audio-3.1-live

`live_audio.py` 把一段录音送进 `qwen-audio-3.1-live` 的实时双工会话，收回语音回复和字幕。只用标准库（自带最小 WebSocket 客户端），不需要 `pip install`。

准备一段 16 kHz / 16-bit / 单声道录音：

```bash
say -v "Flo (中文（中国大陆）)" -o input.aiff "请从一数到三"
ffmpeg -i input.aiff -ar 16000 -ac 1 -c:a pcm_s16le input.wav
```

运行：

```bash
python3 live_audio.py input.wav                    # 默认共享入口，不需要业务空间 ID
python3 live_audio.py input.wav --json             # 机器可读结果
python3 live_audio.py input.wav --front-model qwen-audio-3.1-realtime-flash
DASHSCOPE_WORKSPACE_ID=llm-xxx python3 live_audio.py input.wav   # 官方百炼业务空间专属域名
```

- URL 里的 `model=qwen-audio-3.1-live` 选择服务入口；`session.model` 默认 `qwen-audio-4.0-realtime-preview`（文档推荐的双工前台模型），可用 `--front-model` 改。
- 音频约定：上行 `session.input_audio.append` 发 16 kHz / 16-bit / 单声道 PCM（20 ms 一帧）；下行 `session.output_audio.delta` 是 24 kHz PCM，脚本按此写成 WAV；字幕来自 `session.output_transcript.delta`。
- 录音发完会补 3 秒静音，再等 `--timeout`（默认 15s）收回复；回复 WAV 默认裁掉首尾静音，`--keep-silence` 保留原始数据。
- 旧 `/api-ws/v1/realtime` 通道的事件名不同（`input_audio_buffer.append`），不适用本脚本；`--ws-url` / `--turn-detection` 仅供调试。
- 按会话时长计费，单次会话至少 3 秒；一次 demo 跑下来约 20 秒。

## 决策模型测试：decision-model

`decision-model` 不是聊天模型，走 TypeSafe System One 协议（`POST /compatible-mode/v1/systemone`），一次前向返回结构化决策，不生成文本。`test_decision.py` 用一个工单分流示例同时覆盖三种题型：

- `choice`：派单团队（多选一，返回选项 + 概率 + 置信度）
- `noul`：是否升级（是/否，返回 P(yes)）
- `score`：严重度（有序量表，返回概率加权等级 + 各级概率）

```bash
python3 test_decision.py                          # 默认工单分流示例
python3 test_decision.py --json                   # 机器可读结果
python3 test_decision.py --state "这段评论是否在索要退款？"
python3 test_decision.py --image https://example.com/ticket.png   # 附加共享图片
DASHSCOPE_WORKSPACE_ID=llm-xxx python3 test_decision.py           # 官方百炼业务空间域名
```

脚本会校验答案是否齐全、`type` 是否匹配、`choice` 是否落在选项内、`score` 是否在等级范围内、概率之和是否为 1、置信度是否在 0–1，任何一项不符就以非 0 退出。端点默认用共享入口 `https://maas.qianwenaiapi.com/compatible-mode/v1/systemone`，可用 `--base-url` 覆盖。

接口本身不做流式、Function Calling、联网搜索或结构化文本输出；一次请求最多 16 道题，`choice` 选项和 `score` 等级上限都是 255。

把决策接到 Agent 入口的示例见 [execute_tool_decision/](execute_tool_decision/)：输入任务文本，输出 `direct_reply` / `execute_with_llm` / `execute_with_harness` 三选一。

## 已验证

- 模型列表：`GET /compatible-mode/v1/models` 返回 **195 个模型**，除 Qwen 全系（`qwen-flash`、`qwen-plus`、`qwen3.8-max`、`qwen4-max` 等）外，还聚合了 GLM（`glm-5.4`、`ZHIPU/GLM-5.4`）、Kimi（`kimi-k3.1-pro`、`kimi/kimi-k3`）、DeepSeek（`deepseek-v4.1-flash`、`vanchin/deepseek-v3.2-think`）、StepFun（`stepfun/step-5`）、MiniMax 以及图像 / 语音 / embedding / rerank 模型。
- 对话：`POST /compatible-mode/v1/chat/completions`，`qwen-flash`、`qwen-plus`、`qwen3.5-flash` 均正常返回（`qwen3.5-flash` 会额外返回 `reasoning_content`，探针只取 `content`）。
- 鉴权：标准 `Authorization: Bearer <key>`；`/models` 与 `/chat/completions` 都接受这把 key。
- 默认模型选 `qwen-flash`：便宜、稳定、无思考过程，适合冒烟测试。
- 语音：`live_audio.py` 在共享入口 `wss://maas.qianwenaiapi.com/api-ws/v1/live?model=qwen-audio-3.1-live` 跑通 —— 1.85s 中文录音得到字幕和回复音频，`--json` 输出可被 `json.load` 直接解析；官方业务空间域名同样支持，只是需要填入该 key 所属空间的 ID。
- 决策：`test_decision.py` 在共享入口跑通 —— 工单示例得到 `department=billing`（confidence ≈ 0.99）、`escalate` P(yes) ≈ 0.998、`severity` ≈ 2.0/3，`input_tokens` 与 `latency_ms` 正常；`--image` 图片输入和 `--json` 输出也都验证过。

## 已知坑

- base_url 必须带 `/compatible-mode/v1`：`https://dashscope.aliyuncs.com/api/v1` 是 DashScope 原生协议，响应结构不同（模型列表在 `output.models` 下，字段名是 `model` 而非 `id`），通用探针不适用。
- 这把 key 属于**国内站**；国际站 `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` 返回 `401 invalid_api_key`。换站要连同 key 一起换。
- 只有 OpenAI 兼容协议，没有 Anthropic 的 `/messages`（请求返回 404），所以 `protocols` 只声明 `openai`。
- 模型名大小写与斜杠有意义（`ZHIPU/GLM-5.4`、`kimi/kimi-k3`），传参时别手改。
- Qwen-Audio-Live 的下行音频会持续推送静音帧，不裁剪的话 `reply.wav` 会比实际说话长十几秒；demo 默认裁掉首尾静音。
- 官方百炼的 live 域名必须写成 `{WorkspaceId}.cn-beijing.maas.aliyuncs.com`，且 key 与业务空间属于同一账号，否则返回 `403 Endpoint.AccessDenied`；共享入口 `maas.qianwenaiapi.com` 不需要 workspace ID。
- `decision-model` 不在 `/models` 列表里，也不能用 `/chat/completions` 探测；它的端点是 `/compatible-mode/v1/systemone`。`dashscope.aliyuncs.com` 上这个路径返回 404，共享入口要用 `maas.qianwenaiapi.com`，官方入口要带业务空间域名。
