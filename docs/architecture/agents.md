---
status: stable
owner: gameforge
updated: 2026-12-02
---

# Agent

核对日期：2026-12-02。依据 `src/core/graph/workflow.py` 的 `_build_graph`、`_code_generator_node`，以及 `src/agents/` 下仍继承 `BaseAgent` 的类。

保留 7 个 Agent。需求解析并进游戏设计（设计器直接读用户原文）。编排改成 `src/core/graph/scheduler.py` 的普通函数，图上仍有名为 `orchestrator` 的节点，但没有编排 Agent。审查、重构、测试桩、主审查已从代码流水线删除。

## 图

```
game_designer → planner → orchestrator → code_generator
                              ▲                  │
                              └── continue ──────┘
```

| 节点 | 实现 | 读 | 写 |
|---|---|---|---|
| `game_designer` | `GameDesignerAgent` | `project_context.requirements` | `game_design_model` |
| `planner` | `PlannerAgent` | GDM | `task_plan`（含 `type=scene` 的任务） |
| `orchestrator` | `assign_or_finish` | `task_plan` | `current_task_id`，或结束 |
| `code_generator` | 见下表 | 当前任务 | 代码、场景、UI 或音频，并更新任务状态 |

图的边不按任务类型分叉。每个任务都进 `code_generator`，再在节点内部按 `task.type` 分发（`_code_generator_node`）：

| `task.type` | 实际执行 | 返回 |
|---|---|---|
| `ui` | `UIGeneratorAgent` | UI 场景 |
| `audio` | `AudioGeneratorAgent` | 音频资产 |
| `scene` | `await _run_scene_task` → `SceneGeneratorAgent.execute` | `scene_status`、`scene_path`、`scene_ir`、`scene_events` |
| 其他代码任务 | `CodeGeneratorAgent.run_pipeline` | `code_generated` 等 |

`run_pipeline` 生成脚本后做统一校验。有校验错误才调用 `DebuggerAgent.submit_feedback`。它不再调用审查、重构、测试生成或主审查。

场景事件先放进状态通道 `scene_events`，节点结束后再回放到 SSE。IR 在事件发出前已经落盘。

工作流在图外还会调用同一个 `DebuggerAgent`：gd-guard、运行时冒烟、以及开启时的 playtest。

## 七个 Agent

| 类 | 职责 |
|---|---|
| `GameDesignerAgent` | 需求文本 → Game Design Model |
| `PlannerAgent` | GDM → 任务列表 |
| `CodeGeneratorAgent` | 任务 → GDScript |
| `SceneGeneratorAgent` | 场景描述与 `.tscn` |
| `DebuggerAgent` | 按错误重写脚本 |
| `UIGeneratorAgent` | 按 GDM 写 UI |
| `AudioGeneratorAgent` | 按 GDM 写音频 |

`ArtDirector`（`src/agents/art_director.py`）不是 `BaseAgent`。素材锻造在要生图或写贴图意图时调用它。

## 场景生成：已经在图内

`docs/research/04_场景生成调研.md` 写过：场景任务被当成非代码任务跳过并标完成，真正的生成用 `asyncio.create_task` 在图外并行。`README` 也曾写成「与主工作流并行」。

现行代码不是那样：

- `_build_graph` 没有单独的 scene 节点，也没有第二条并行边。
- `_code_generator_node` 看到 `TaskType.SCENE` 就 `return await self._run_scene_task(...)`。
- `_run_scene_task` 再 `await self._run_scene_generation(...)`。全仓库对 `_run_scene_generation` 的调用只有这一处，没有 `create_task`。
- 场景字段放进节点返回值，经 LangGraph 通道合并。注释写明以前写外层 dict 会被静默丢掉（`src/core/state/game_state.py` 附近）。

所以场景生成和代码生成是**排队**的：编排器一次派一个任务，场景任务轮到时才在同一个节点里跑完。它不是和代码生成同时进行的后台任务。

`_run_scene_generation` 的旧文档字符串曾写「并行运行」。该字符串已改成与调用关系一致。调研正文保留为历史记录，文首有过期说明。
