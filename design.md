# maas-101

## 介绍

面向所有 MaaS（Model-as-a-Service）供应商的**统一接入测试台**：一个供应商一个目录，凭证就地保存为 `.apikey`（永不入库），用通用的 OpenAI / Anthropic 协议探针快速验证“这把 key 能不能用、这个模型支持什么”，并输出可对比的能力矩阵。

`.apikey`：真实凭证，**只存在于本地/CI 运行期**，权限 `600`，被 `.gitignore` 忽略。