# execute_tool_decision

用 `decision-model` 给任务分档：输入一段任务文本，按难度输出三种执行路径之一。适合放在 Agent 入口做路由，避免所有请求都直接丢给最重的 harness。

## 三种决策

| 决策 | 含义 | 典型输入 |
| --- | --- | --- |
| `direct_reply` | 简单问候/闲聊/直接回答，不需要工具，也不需要 LLM | “你好，介绍一下你自己”“谢谢” |
| `execute_with_llm` | 一次 LLM 调用或一次单步工具调用即可完成，含需要推理/分析/搜索的任务 | “列出当前目录文件”“搜索今天的 AI 新闻”“分析这个报错的根因”“把这段话翻译成中文” |
| `execute_with_harness` | 需要改代码、生成代码或多步骤工具执行，走规划—执行—验证—迭代 | “修一下这个 bug 并补测试”“把项目从 Python 2 迁移到 Python 3” |

> 旧版的 `execute_without_thinking` / `execute_with_thinking` 已合并为 `execute_with_llm`：
> 只要一次 LLM 调用能搞定，就不再区分调用时要不要“思考”。

`decision-model` 返回的是 `choice` 的概率分布和置信度，不生成文本；三档的判定标准写在 [decision.py](decision.py) 的 `CRITERIA` 里，可以按自己的 Agent 能力边界调整。

## 用法

```bash
cd aliyun/execute_tool_decision
python3 decision.py "你好，介绍一下你自己"
python3 decision.py "搜索一下今天的 AI 新闻"
python3 decision.py "分析这个 ConnectionRefusedError 的根因"
python3 decision.py --quiet "把整个项目迁移到 Python 3"   # 只输出决策名
python3 decision.py --json "帮我把这段话翻译成中文"       # 完整 JSON
echo "读取 README.md 的前 20 行" | python3 decision.py     # 从 stdin 读
```

输出示例：

```
输入: 分析这个报错的根因：ConnectionRefusedError: [Errno 61] Connection refused，并给出修复方案
决策: execute_with_llm
置信度: 0.9907
概率:
  direct_reply          0.0039
  execute_with_llm      0.9930 ←
  execute_with_harness  0.0028
延迟: 87.4 ms, input_tokens: 361
```

## 一键执行

[execute_with_decision.py](execute_with_decision.py) 在决策之后直接执行对应动作：

- `direct_reply`：什么都不做，直接退出
- `execute_with_llm`：把输入包成一次 chat 请求，调 `qwen3.8-flash` 并打印回答
- `execute_with_harness`：执行 `dsh --profile headless "<输入>"` 并打印输出

```bash
python3 execute_with_decision.py "你好"                          # 无输出，直接退出
python3 execute_with_decision.py "把这段话翻译成中文：hello"      # 打印 qwen 回答
python3 execute_with_decision.py "修一下这个 bug 并补测试"        # 打印 dsh 输出
python3 execute_with_decision.py --json "解释一下幂等"            # 结构化结果
```

`dsh` 需在 `PATH` 中且能用自己的方式拿到模型凭证（例如 `DEEPSEEK_API_KEY`）；`--json` 会额外返回 `action`、模型输出或 harness 的退出码与标准输出/错误。

## 端点与凭证

- 默认共享入口：`https://maas.qianwenaiapi.com/compatible-mode/v1/systemone`
- 官方百炼：`https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/systemone`，用 `--workspace` 或 `DASHSCOPE_WORKSPACE_ID` 指定
- 凭证复用上级目录：环境变量 `ALIYUN_API_KEY` → `../.apikey`
- `--base-url` 可整体覆盖 endpoint，`--model` 可切 `decision-model-preview`

## 实现说明

- 请求体就是 System One 协议：`state` 是用户任务文本，`questions.decision` 是三选一的 `choice` 题。
- 返回的 `choice`、`confidence`、`probabilities` 会做校验（决策名合法、概率和为 1、置信度在 0–1），异常时以非 0 退出。
- `--quiet` 适合 shell 管道，`--json` 适合程序消费；默认人类可读。
- 低置信度（< 0.5）只在 stderr 提示，不改变模型选择。

参考：[决策模型 API](https://help.aliyun.com/zh/model-studio/decision-model-api)、[decision-model 模型详情](https://help.aliyun.com/zh/model-studio/decision-model-stable)。
