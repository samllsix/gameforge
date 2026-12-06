---
status: stable
owner: gameforge
updated: 2026-10-02
---

# 文档索引

现有文档仍在原路径。目标目录树见 [DOCUMENTATION_PLAN.md](DOCUMENTATION_PLAN.md)，搬家尚未开始。

架构现状以 [architecture/overview.md](architecture/overview.md) 和 [architecture/agents.md](architecture/agents.md) 为准。术语见 [GLOSSARY.md](GLOSSARY.md)。

## 从这里开始

| 文档 | 读它的原因 |
|---|---|
| [README.md](../README.md) | 项目入口：能做什么、怎么跑 |
| [API_KEYS.md](API_KEYS.md) | 各模型密钥到哪里申请 |
| [README_GODOT.md](README_GODOT.md) | 生成出来的 Godot 项目长什么样 |
| [MCP_README.md](MCP_README.md) | MCP 服务怎么接 |
| [MCP_DEPLOYMENT_GUIDE.md](MCP_DEPLOYMENT_GUIDE.md) | MCP 怎么部署 |
| [architecture/agents.md](architecture/agents.md) | Agent 谁在图里、场景生成现在走哪条路 |

## 架构与决策

| 文档 | 角色 |
|---|---|
| [architecture/overview.md](architecture/overview.md) | 模块与 9 段流水线（现行真源） |
| [architecture/agents.md](architecture/agents.md) | Agent 清单与场景生成裁决（现行真源） |
| [DESIGN_INTENT.md](DESIGN_INTENT.md) | 设计意图档案，保留全文，不替代现行架构说明 |
| [gameforge-tech-analysis.md](gameforge-tech-analysis.md) | 技术分析存档 |
| [QUALITY_DIAGNOSIS.md](QUALITY_DIAGNOSIS.md) | 生成质量诊断 |
| [GLOSSARY.md](GLOSSARY.md) | 术语 |

## 规划

| 文档 | 内容 |
|---|---|
| [DOCUMENTATION_PLAN.md](DOCUMENTATION_PLAN.md) | 文档体系落地计划（本索引是其中第一刀） |
| [ROADMAP.md](ROADMAP.md) | 演进路线 |
| [gameforge-optimization-plan.md](gameforge-optimization-plan.md) | 优化方案 |
| [AGENT_SERVICE_PLAN.md](AGENT_SERVICE_PLAN.md) | Agent 服务方案 |
| [ANIM_PIPELINE_PLAN.md](ANIM_PIPELINE_PLAN.md) | 玩家动画多源出帧 |
| [ART_QUALITY_PLAN.md](ART_QUALITY_PLAN.md) | 美术质量 |
| [M4-03_EntityIR视觉字段方案.md](M4-03_EntityIR视觉字段方案.md) | EntityIR 视觉字段 |
| [realtime-preview-design.md](realtime-preview-design.md) | 实时预览 |

## 调研

调研记录按写作时的代码下的结论。和现行架构冲突时，以 `architecture/` 为准。

| 文档 | 内容 |
|---|---|
| [research/00_总体串联方案.md](research/00_总体串联方案.md) | 总纲与修复台账 |
| [research/01_工作流编排调研.md](research/01_工作流编排调研.md) | 工作流编排 |
| [research/02_Agent层调研.md](research/02_Agent层调研.md) | Agent 层 |
| [research/03_LLM层调研.md](research/03_LLM层调研.md) | LLM 层 |
| [research/04_场景生成调研.md](research/04_场景生成调研.md) | 场景生成（文首已标明「图外并行」过期） |
| [research/05_gd-guard闸门调研.md](research/05_gd-guard闸门调研.md) | gd-guard |
| [research/06_Godot引擎集成调研.md](research/06_Godot引擎集成调研.md) | Godot 集成 |

## 给 Agent 与技能

| 文档 | 内容 |
|---|---|
| [CLAUDE.md](../CLAUDE.md) | 仓库内 Agent 指令，不是给人的贡献指南 |
| [agent_skills/audio_gen/overview.md](../agent_skills/audio_gen/overview.md) | 音频生成技能说明 |
