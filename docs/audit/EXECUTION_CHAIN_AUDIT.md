# 执行链审计

审计日期：2026-12-02  
入口：`POST /api/v1/generate`、`/api/v1/generate_sync`、`/api/v1/generate_stream`（`src/api/main.py`）。三者都 `create_workflow(config)` 后进入 `GameDevWorkflow._execute`。  
图定义：`src/core/graph/workflow.py` `_build_graph`。

## 1. 图的真实拓扑

```
requirement_analyzer
        │  固定边
        ▼
   game_designer
        │  固定边
        ▼
     planner
        │  固定边
        ▼
  orchestrator  ◄──────────────┐
        │  固定边              │ continue
        ▼                      │
  code_generator ──────────────┘
        │
        └── is_complete → END
```

节点注册只在 L232–L235。条件边只在 L248–L255。没有 SceneGenerator、CodeReviewer、Refactor、TestGenerator、Debugger、MainReviewer、Reflector 节点，也没有指向它们的边。

`code_generator` 节点内部按任务类型分流（L397–L405）：

| `task.type` | 实际函数 |
| --- | --- |
| `ui` | `UIGeneratorAgent.execute` |
| `audio` | `AudioGeneratorAgent.execute` |
| `scene` | `_run_scene_generation` → `SceneGeneratorAgent.execute` |
| 其他（含 `code`、`documentation`） | `CodeGeneratorAgent.run_pipeline` |

`run_pipeline` 的顺序是生成 → 静态审查 → 重构（默认空） → 测试桩 → 条件修复 → 最终检查（L774–L870）。这些步骤的失败不改变条件边。条件边只读 `is_complete`（L551–L555）。

## 2. 阶段表（图之外）

`PIPELINE_PHASES`（L1823–L1833）在图结束后继续：

| 顺序 | 方法 | 默认是否做实事 |
| --- | --- | --- |
| setup | `_phase_setup` | 仅 `sandbox.enabled`。配置为 false（`config.yaml` L195–L196） |
| recipe | `_phase_recipe` | 配方库默认开启。命中则 `ctx.stop=True`，后面的图和验证都不跑 |
| memory | `_phase_memory` | `ProjectMemory.load`，不写入提示词 |
| graph | `_phase_graph` | `ainvoke` 或 `astream_events` |
| metrics | `_phase_metrics` | 按任务状态和 `fix_history.success` 打点 |
| post | `_phase_post` | 文本校验、`run_evaluation`、把 warnings 写入记忆文件 |
| godot | `_phase_godot` | 场景状态为 skipped/pending/None 时走一轮 headless 写盘+`check_scripts` |
| verify | `_phase_verify` | gd-guard、冒烟、可选试玩 |
| finalize | `_phase_finalize` | 流式 `complete` 事件；沙箱合并 |

流式模式里图异常会发 error 事件，然后**继续** post/godot/verify/finalize（`_phase_graph` L1922–L1924 不 re-raise）。批处理模式图异常会抛出，API 同步接口变成 500。两种入口对“业务失败”的处理都不看冒烟结果。

## 3. 逐段核对

下列每一段对应任务书中的环节。字段顺序固定。

### 3.1 用户需求进入系统

- 功能名称：需求入站
- 相关文件和函数：`generate_code_sync` L561–L588
- 实际调用链：请求体 `requirements/engine/project_name` → `project_context`
- 当前真实实现情况：字符串原样进入 state。无单独的需求持久化成功标准。
- 真实性等级：L2（数据确实往下传）
- 存在的问题：同步响应 `success=True` 只表示函数返回。
- 问题产生的原因：响应模型把“已执行”做成布尔成功。
- 需要怎样修改：增加 `business_ok`。
- 修改后的验收标准：冒烟失败的夹具返回 `business_ok=false`。
- 优先级：P0

### 3.2 GameDesigner

- 是否真实执行：是，图的第二个节点。
- 是否调用真实模型：`GameDesignerAgent.generate_design_model` 调用 `llm.chat`。Stub 模式抛错后走 `_fallback_gdm`。
- 是否存在 Mock 或模板降级：关键词 `_fallback_gdm`；`_normalize_gdm` 合成模块。
- 输入是否来自上游真实执行结果：优先 `game_spec`。若需求分析节点吞掉异常，则直接用原始字符串，阶段名仍显示需求分析已完成。
- 输出是否被下游真正使用：是，`PlannerAgent.plan` 读 `game_design_model`。
- 是否存在固定返回值：兜底 GDM 的相机、系统列表、Player 实体是关键词模板。
- 是否存在未执行但报告成功的情况：兜底仍返回 `design_complete`。
- 是否有真实异常处理和失败状态：图节点把异常写入 `error_log` 且 `current_phase=error`（workflow L360–L361），但兜底不是异常。
- 真实性等级：L2
- 优先级：P1

### 3.3 Planner

- 是否真实执行：是。
- 是否调用真实模型：有 GDM 时不调用。默认链有 GDM。
- 是否存在 Mock 或模板降级：无 GDM 时 `match_template` 使用 `config/templates/godot_2d_platformer.json` 等；再失败才 LLM；LLM 失败 `_fallback_parse_document`。
- 输入是否来自上游：是，GDM。
- 输出是否被下游使用：`task_plan` 被 Orchestrator 消费。`acceptance_criteria` 与空的 `asset_id` 没有消费者。
- 是否存在固定返回值：每个 GDM 固定追加“构建游戏场景”和“生成项目文档”（planner L239–L275）。
- 是否存在未执行但报告成功：文档任务稍后被标完成，见代码节点。
- 失败状态：`plan()` 异常才让节点进入 error。空验收条件不算失败。
- 真实性等级：L2 规则 / LLM 未在默认链执行
- 优先级：P1

### 3.4 Orchestrator

- 是否真实执行：每条任务循环一次，直到 `is_complete`。
- 是否调用真实模型：否。
- Mock/模板：无，是规则。
- 输入：上游 `task_plan`。CodeGenerator 回写的状态若把任务标成 completed，本节点不会再选它。
- 输出：`current_task_id` 被代码节点使用。`assigned_agent` 被忽略。
- 固定返回值：无任务时固定 `is_complete=True`，包括“只剩 failed 任务”的情况（orchestrator L56–L60，扫描只看 pending）。
- 未执行但成功：失败任务被当成队列清空。
- 异常：节点 `except` 返回 `current_phase=error`（workflow L546–L547），**不**设置 `is_complete`。下一次若从代码节点回来仍可能继续，取决于 error 阶段是否留下 pending 任务。
- 真实性等级：L2
- 优先级：P0（失败即完成）

### 3.5 SceneGenerator

- 是否真实执行：仅当计划里存在 `type=scene` 且被编排到。`_plan_from_gdm` 总会追加场景任务。配方命中时整图跳过，场景只来自配方字段。
- 是否调用真实模型：`genre` 落在 `GENRE_SPECS` 时不调用，直接 `fill_template`。
- 模板降级：Level 3 `default_scene_ir`，Level 4 `_platformer_scene` 等硬编码字典。
- 输入：GDM、需求、任务列表、`file_metadata`。代码任务若未写 metadata，脚本绑定信息为空。
- 输出：`scene_description` 进入后续 `build_production_tscn`。`scene_ir` 写入 `projects/<id>/.scene_ir.json`（`_persist_scene_ir` L684–L714）。
- 固定返回值：`auto_build_scene=false` 时状态固定 `skipped`，消息固定“自动构建已关闭”。该状态在 `_run_scene_task` 仍标任务 completed。
- 未执行但成功：skipped 即完成。`compile_status=skipped` 即使文件已写。
- 失败状态：异常使 `scene_status=error`，任务标 failed（workflow L436–L441、L770–L773）。
- 真实性等级：L2
- 优先级：P0

### 3.6 CodeGenerator

- 是否真实执行：每个 `code`/`documentation` 任务执行 `run_pipeline`。
- 是否调用真实模型：组件模板或整机模板命中则否。
- 模板降级：`godot_templates.build_artifact`、`_fallback_generate`、文档占位 markdown。
- 输入：当前任务与 GDM。场景描述通常还没产生（场景任务依赖全部代码任务，planner L242），所以 `_gameplay_contract_block` 里“场景实体名册”（code_generator L299–L304）在生成玩家脚本时经常是空的。代码**不是**根据已构建场景写的。
- 输出：合并进 `code_generated`。Godot 阶段读取。
- 固定返回值：任务名不含已知关键词时 `_generate_godot_generic` 返回带 `pass` 的 `extends Node`。
- 未执行但成功：空产物、非代码占位、审查未过，任务都已 completed。
- 失败状态：pipeline 抛异常才 `current_phase=error`，且该返回值不含 `task_plan`，任务可能停留 pending，编排会再次派发，直到递归上限。这是与“空产物标完成”相反的另一条缺口。
- 真实性等级：L2
- 优先级：P0

### 3.7 CodeReviewer → Refactor → TestGenerator

- 是否真实执行：在 `run_pipeline` 内顺序调用，不是图节点。
- 是否调用真实模型：审查默认否；重构否；测试否。
- Mock/模板：测试文件是 f-string 模板，含恒真断言。
- 输入：同一轮 `code_artifacts`，不是引擎诊断。
- 输出：审查 dict 与测试文件进入 state。重构不改内容。`test_report` 仍为空。
- 固定返回值：Refactor fast_mode 返回输入；TestGenerator 对无 `class_name` 返回空列表。
- 未执行但成功：`final_check.passed=False` 仍随 pipeline 返回 `current_phase=code_generated`。
- 失败状态：这些类内部大多吞掉 LLM 异常（审查、主审查）。重构无失败态。
- 真实性等级：L1
- 优先级：P0（审查不拦截）/ P1（重构与测试）

### 3.8 Godot Headless

- 是否真实执行：`_phase_godot` → `_try_godot_pipeline_headless` 在编辑器路径通过 `GodotEditor.validate` 时执行。`validate` 要求二进制文件、项目目录、`project.godot` 都存在（`engine/godot/__init__.py` `GodotCompiler.validate` L62–L75）。无路径时发 `scene_skipped`，流程继续。
- 是否调用真实模型：否。
- 模板降级：无引擎则跳过。
- 输入：`code_generated` 与 `scene_description`。
- 输出：磁盘上的 `.gd` 与 `scenes/main.tscn`。事件 `compile_result`。
- 固定返回值：无脚本时函数直接 `return`（workflow L1301–L1303），不发失败事件。
- 未执行但成功：`check_scripts` 在检查脚本未拷入工程、且 stderr 不被解析器识别时，`errors=[]`，事件状态 `success`（workflow L1417–L1421）。退出码不参与判断。
- 失败状态：解析到的错误会发 `status=error`，但**不会**调用 Debugger。修复循环在 `_godot_compile_loop_headless`，主阶段不调用它。
- 真实性等级：写盘 L2；编译结论 L1（直到检查脚本与退出码被纳入）
- 优先级：P0

`_godot_compile_loop` 调用关系：

- 定义：workflow L777
- 内部转到 `_godot_compile_loop_headless` L798
- `src/` 下无其他引用
- 唯一外部调用：`tests/unit/test_headless_compile.py` 直接调未绑定方法

因此“导入 → 编译 → 修复 → 再编译”这条注释描述的是死路径，不是默认执行链。

### 3.9 Debugger

- 是否真实执行：pipeline 有 error_log 时；gd-guard 拦截时；冒烟失败时；试玩失败且试玩开启时。编译主路径不执行。
- 是否调用真实模型：`submit_feedback` 在 error_log 非空时 `llm.chat`。
- 模板降级：解析失败不改文件，`success=False`。
- 输入：上游错误字符串 + 当前全部 gd 文本。冒烟只传前 5 条片段的前 200 字（workflow L1059–L1062）。
- 输出：替换 `code_generated`。冒烟路径会 `import_files` 再跑（L1073–L1082）。
- 固定返回值：无错误时原样返回历史（debugger L64–L68），不增 success。
- 未执行但报告成功：模型只要输出了可解析代码块，`success=True`，复检尚未发生。
- 失败状态：兜底记录是真实失败。gd-guard 外层 `except: pass` 会在修复抛错时放行（workflow L223–L225）。
- 真实性等级：L2，不是 L3
- 优先级：P0

### 3.10 MainReviewer 与最终输出

- 是否真实执行：每个代码任务的 pipeline 末尾。
- 是否调用真实模型：默认否。
- 输入：当时的 artifacts。场景往往尚未生成。
- 输出：`final_review_result`。`_phase_finalize` 的 complete 事件不包含 `passed`（workflow L2066–L2083）。同步 API 不返回该字段。
- 固定返回值：无 warning 时 `passed=True`，即使引擎没跑。
- 未执行但成功：门禁结果不进入 `is_complete` 计算。配方路径的 complete 事件写 `runnable: True`（L1750）。
- 失败状态：warnings 非空则 `passed=False`，然后被忽略。
- 真实性等级：L1
- 优先级：P0

最终落到磁盘的文件来自两处：`SceneGenerator.execute` 在 auto_build 时直接写；`GodotEditor.import_files` 在 Godot 阶段写。`project.godot` 可能来自 `_ensure_project_skeleton` 的最小模板（workflow L610–L632）。这能产生可拷贝的工程目录。它不等于引擎已加载成功，也不等于玩法已验收。

## 4. 循环退出条件

| 循环 | 退出条件 | 问题 |
| --- | --- | --- |
| 图 orchestrator/code | `is_complete` 或 LangGraph `recursion_limit`（至少 100） | 失败任务不算未完成；递归上限是崩溃阀，不是业务阀 |
| 冒烟修复 | `runnable` 或尝试次数 `max_fix_attempts+1`（默认 3 次运行） | 引擎缺失时第一次就 `runnable=True`，循环不修复 |
| 试玩修复 | `ok`、`skipped` 或 `max_fix_attempts`（配置默认额外 1 次） | 功能默认关闭 |
| gd-guard | 重扫仍 block 才返回 True | 扫描器异常则放行 |
| 编译修复环 | 最多 3 轮或错误为空 | 主流程不进入 |

## 5. 一条默认请求的真实轨迹（平台跳跃、有 GDM、无 Godot 路径）

1. RequirementAnalyzer 请求模型或关键词 spec。  
2. GameDesigner 请求模型或关键词 GDM，genre 多为 platformer。  
3. Planner 不请求模型，投影模块 + 场景任务 + 文档任务。  
4. Orchestrator 选第一条 pending。  
5. CodeGenerator 对“玩家/敌人/金币”类任务名命中组件模板，不请求模型；审查做子串检查；重构返回原文；写出占位测试；文档任务写 `docs/<id>.md` 并完成。  
6. 场景任务命中品类模板，不请求模型；`auto_build_scene` 默认 false，状态 skipped，任务 completed。  
7. Orchestrator 发现没有 pending，`is_complete=True`。  
8. `run_evaluation` 用括号匹配打编译分，任务完成率接近 100%。  
9. Godot 阶段因无二进制发 skipped。  
10. 冒烟因无 `scene_path` 返回 `runnable: None`（若前面 auto_build 写过场景且无二进制，则会 `runnable: True`）。  
11. 同步 API 返回 `success: true`。

这条轨迹里，模型调用集中在步骤 1 和 2。其余“Agent”在默认平台需求上不调用模型。引擎不参与成功判定。

## 6. 结论

执行链是连通的，数据从需求传到文件字典。链上的成功位在多个点与业务结果断开：任务完成早于审查，场景跳过仍完成，编译修复环不在链上，门禁不在链尾，HTTP 成功不读链尾。把这些断点接上之前，这条链的可观察结果是“流程结束并可能写出草稿”，不是“游戏经引擎验收”。
