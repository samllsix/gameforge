---
status: stable
owner: gameforge
updated: 2026-10-02
---

# 架构总览

这是模块划分和流水线阶段的现行说明。设计取舍的长文仍在 [DESIGN_INTENT.md](../DESIGN_INTENT.md)，不要把那边当成「现在代码怎么跑」。

Agent 清单和场景生成路径见 [agents.md](agents.md)。

## 模块

| 目录 | 做什么 |
|---|---|
| `src/api/` | FastAPI：生成、预览、健康检查 |
| `src/pipeline/` | 并行波次之后的正式组装：贴图、脚本、UI 挂进主场景 |
| `src/core/graph/` | LangGraph 工作流，`GameDevWorkflow` |
| `src/core/state/` | `GameDevState`、任务类型 |
| `src/core/recipes.py` | 已验证配方 |
| `src/agents/` | 各角色。多数不是图节点 |
| `src/engine/godot/` | 场景构建、贴图锻造、玩家动画、headless 构建 |
| `src/image/` | 文生图客户端、像素风、程序化精灵 |
| `src/mcp/` | 图像、引擎、资产等 MCP 服务 |
| `src/sandbox/` | 任务工作区 |
| `src/eval/` | 产物评测 |
| `godot_plugin/` | 编辑器侧插件源 |
| `tools/gd-guard/` | 危险 API 扫描器 |

## 外层九段

`run()` 和 `run_with_streaming()` 共用 `GameDevWorkflow.PIPELINE_PHASES`（`src/core/graph/workflow.py`）。顺序就是执行顺序：

1. `setup` — 沙箱工作区
2. `recipe` — 命中则停，不再跑主图
3. `memory` — 读项目记忆
4. `graph` — 主图
5. `metrics` — 计数
6. `post` — 校验与产物
7. `godot` — 条件满足时 headless 构建
8. `verify` — gd-guard、冒烟、playtest
9. `finalize` — 完成事件，合并沙箱

主图节点四个，边是固定的。`orchestrator` 是调度函数，不是 Agent：

```
game_designer → planner → orchestrator → code_generator
                                              │
                                              └─ 还有任务则回到 orchestrator，否则 END
```

`code_generator` 这个名字是历史节点名。它按当前任务类型分发代码、场景、UI、音频。同一波里依赖已满足的任务并行执行，默认最多 4 条（`agents.max_concurrent`）。场景描述不再等待全部脚本写完；`src/pipeline/assemble.py` 在图结束后把贴图、脚本和 UI 场景挂进 `scenes/main.tscn`。见 [agents.md](agents.md)。

## 和旧文档的关系

| 旧文档 | 现在怎么用 |
|---|---|
| [DESIGN_INTENT.md](../DESIGN_INTENT.md) | 为什么这样设计，全文保留 |
| [gameforge-tech-analysis.md](../gameforge-tech-analysis.md) | 技术分析存档 |
| [research/01_工作流编排调研.md](../research/01_工作流编排调研.md) | 编排问题的当时记录 |
| [research/02_Agent层调研.md](../research/02_Agent层调研.md) | Agent 层的当时记录 |
| [CLAUDE.md](../../CLAUDE.md) | 给仓库内 Agent 的指令，其中 `python -m src.db.init` 已失效 |
| [README.md](../../README.md) | 给人看的入口；架构细节以本目录为准 |
