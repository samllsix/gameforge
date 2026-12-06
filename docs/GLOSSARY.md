---
status: stable
owner: gameforge
updated: 2026-10-02
---

# 术语

| 术语 | 含义 | 代码位置 |
|---|---|---|
| Agent | 实现 `BaseAgent` 的一个角色。图上只有 5 个节点；审查、重构、测试、修复在代码生成 Pipeline 内部 | `src/agents/base.py`，节点表在 `src/core/graph/workflow.py` 的 `_build_graph` |
| Phase | 两套都叫阶段，不要混。外层是 `PIPELINE_PHASES` 的 9 段；内层是 `CodeGeneratorAgent.run_pipeline` 的 generate→final_check | `workflow.py` 的 `PIPELINE_PHASES`；`src/agents/code_generator/__init__.py` 的 `run_pipeline` |
| Recipe | 冒烟通过后沉淀的整包方案。命中后跳过策划和代码生成，直接落场景并构建 | `src/core/recipes.py` 的 `RecipeStore`；流水线阶段 `recipe` |
| 快路径 | Recipe 命中后的那条短路：`_phase_recipe` 把 `ctx.stop` 设上，后面的图不再跑 | `workflow.py` 的 `_phase_recipe` |
| GDM | Game Design Model。策划 Agent 把需求规格收成品类、实体、胜负条件 | `GameDesignerAgent`；状态字段 `game_design_model` |
| EntityIR | 场景中间表示里的一个实体：角色、碰撞意图、贴图关键词。渲染前还不是 `.tscn` 节点 | `src/agents/scene_ir.py` |
| Scene IR | 一份场景的结构化描述，落盘为项目里的 `.scene_ir.json`，再交给场景构建器写 `.tscn` | `workflow.py` 的 `_persist_scene_ir` |
| gd-guard | 扫描生成脚本里的危险 API。不可用时失败开放，并在 `/health` 里露出来。不提供安全保证 | `tools/gd-guard/`；调用在 `workflow.py` 验证阶段 |
| 图内分发 | `code_generator` 节点按当前任务的 `type` 把活交给场景、UI 或音频生成器，用 `await`，不另起并行任务 | `workflow.py` 的 `_code_generator_node` |
| 图外并行 | 旧行为：场景生成用 `asyncio.create_task` 和主图同时跑。现行代码已经去掉。旧调研里的描述作废 | 见 [architecture/agents.md](architecture/agents.md) |
| Orchestrator | 图节点。选出下一个依赖已满足的任务，写入 `current_task_id`。不自己写代码或场景 | `src/agents/orchestrator/` |
| Task | 规划器产出的一条工作。`type` 决定 `code_generator` 节点把活交给谁 | `src/core/state/game_state.py` 的 `TaskType` |
| Sandbox | 一次生成的隔离工作区。阶段 `setup` 创建，`finalize` 合并 | `src/sandbox/controller.py` |
| Playtest | 声明式输入回放加抓帧。编译通过不等于能玩 | `workflow.py` 验证阶段里的 playtest 记录 |
