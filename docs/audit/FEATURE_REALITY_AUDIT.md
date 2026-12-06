# GameForge 功能真实性审计

审计日期：2026-12-02  
审计范围：当前工作区源码（`src/`、`config/`、`tests/`、`addons/gameforge/`）  
方法：从 API / CLI 入口沿真实函数调用追踪到副作用（写盘、子进程、返回值）。不采信 README、类名或“已实现”注释。  
约束：本次只提交报告，未修改任何业务源码。

等级：

| 等级 | 含义 |
| --- | --- |
| L0 | 只有文档、配置、Prompt 或已删除的类型名 |
| L1 | 有调用和返回值，没有完成该职责对应的业务操作 |
| L2 | 完成真实业务操作，结果可在状态、文件或进程输出中核对 |
| L3 | 失败后修复、重新执行，并用同一次执行的结果决定通过与否 |

启用状态：默认启用 / 可选启用 / 仅测试使用 / 已废弃 / 未接入执行链路。

## 总评

当前默认生成路径可以跑完，并在有 Godot 二进制时把 `.gd` / `.tscn` 写到 `projects/<id>/`。它**不能**被宣传为“十个 Agent 各自调用模型、审查、重构、测试、编译修复后验收可玩”。

默认路径上真正发起 LLM 请求的，主要是需求解析和游戏设计。规划、编排、场景（已知品类）、多数代码任务、审查、重构、测试生成都是规则或模板。编译—修复闭环函数存在，但主流程不调用它。同步 API 在工作流返回后固定 `success=True`。Godot 不可用时，运行时冒烟可以把 `runnable` 记成 `True`。

因此工程成熟度是：**能产出 Godot 工程草稿的模板化流水线（局部 L2），验收与多智能体协作闭环未成立（大面积 L0/L1）。**

## 1. 端到端生成

- 功能名称：用户需求 → 可打开的 Godot 项目
- 相关文件和函数：`src/api/main.py` `generate_code` / `generate_code_sync` / `generate_code_stream`；`src/core/graph/workflow.py` `GameDevWorkflow.run` → `_execute` → `PIPELINE_PHASES`
- 实际调用链：HTTP → `create_workflow` → `run`/`run_with_streaming` → 阶段表 `setup → recipe → memory → graph → metrics → post → godot → verify → finalize`
- 当前真实实现情况：图会执行。阶段异常被多处吞掉后流程继续。批处理成功计数 `record_workflow_run(ctx.success)` 只在图抛异常时变失败（`_execute` L1846–L1866，`_phase_graph` L1920–L1926）。冒烟失败、场景跳过、审查未过都不翻转 `ctx.success`。
- 真实性等级：L2（有文件副作用时）/ 验收宣称 L1
- 存在的问题：`generate_code_sync` 在 `workflow.run` 正常返回后无条件 `success=True`（`src/api/main.py` L583–L588），不读 `runnable`、`error_log`、`scene_status`、`final_review_result.passed`。
- 问题产生的原因：HTTP 成功被定义成“协程没抛异常”，业务失败留在 state 里。
- 需要怎样修改：响应体分开 `accepted` 与 `business_ok`。`business_ok` 仅当目标场景被 Godot 加载且冒烟 `runnable is True` 且 `skip_reason` 为空。
- 修改后的验收标准：Godot 缺失、脚本解析失败、冒烟失败三种夹具下，同步接口 `business_ok` 为 false，且 `error` 字段含引擎输出摘录。
- 优先级：P0
- 启用：默认启用

## 2. LangGraph 主图

- 功能名称：多智能体状态图
- 相关文件和函数：`GameDevWorkflow._build_graph`（`src/core/graph/workflow.py` L227–L257）、`_route_after_code_generator`（L551–L555）
- 实际调用链：`requirement_analyzer → game_designer → planner → orchestrator → code_generator → (continue→orchestrator | END)`
- 当前真实实现情况：五个节点会按边执行。审查、重构、测试、调试、主审查、场景都不是图节点。场景/UI/音频由代码节点按 `task.type` 内部分流（L385–L405）。
- 真实性等级：L2（调度循环） 
- 存在的问题：退出条件只有 `state.is_complete`。任务在生成后立刻标 `completed`（见 CodeGenerator），审查失败不会让边回到修复节点。`recursion_limit = max(max_iterations * 12, 100)`（L1906–L1907），配置里的 `orchestrator.max_iterations` 默认键在 `config.yaml` 的 `agents` 下不存在，实际用代码默认 10，再乘 12。
- 问题产生的原因：M2-03 把后段角色收进 `run_pipeline`，图不再表达失败回路。
- 需要怎样修改：失败任务保持 `failed`/`pending`，路由读取 `final_review_result.passed` 与编译结果；或者删掉“图驱动全流程”的对外表述，改成“线性五节点 + 内部阶段”。
- 修改后的验收标准：构造一个静态审查必失败的脚本，图在修复仍失败后进入显式失败终态，而不是 `is_complete=True`。
- 优先级：P0
- 启用：默认启用

## 3. 配方快速路径

- 功能名称：已验证配方复用
- 相关文件和函数：`_phase_recipe`（L1883–L1892）、`_run_recipe`（L1687–L1755）、`RecipeStore`
- 实际调用链：`recipes.enabled` 默认 `config.get("recipes", {}).get("enabled", True)`（`workflow.py` L106）。`config.yaml` 没有 `recipes` 段，因此**默认开启**。命中后 `ctx.stop = True`，跳过图、后处理之后的验证阶段。
- 当前真实实现情况：命中时确实把配方里的代码写回 state，并尝试 Godot 构建。完成事件里 `runnable` 写死 `True`（L1743–L1750），本路径不调用 `_run_verification_chain`。
- 真实性等级：L1（复用文件是真的；“已验证、可玩”是假的）
- 存在的问题：冒烟被跳过或失败时仍可能把方案存成配方（见冒烟一节），下次命中再宣称可玩。
- 问题产生的原因：快速路径用“没抛异常”代替“引擎复验”。
- 需要怎样修改：命中后必须跑与主路径相同的冒烟；`runnable` 取冒烟结果；`skip_reason` 非空不得命中为成功，也不得再烘焙。
- 修改后的验收标准：用一份 `runnable` 曾被跳过逻辑写成 true 的旧配方回放，新代码不得发 `runnable: true`，除非本次 Godot 进程退出码为 0 且 stderr 无运行时错误。
- 优先级：P0
- 启用：默认启用

## 4. 需求解析 Requirement Analyzer

- 功能名称：自然语言 → Game Spec
- 相关文件和函数：`RequirementAnalyzerAgent.analyze` / `_fallback_spec`；图节点 `_requirement_analyzer_node`（L337–L350）
- 实际调用链：节点调用 `execute` → `llm.chat`。异常或无效 JSON 时 `_fallback_spec` 用关键词填 genre。
- 当前真实实现情况：有真实 LLM 调用，也有关键词兜底。图节点 `except` 只打日志，仍返回 `current_phase: requirement_analyzed`，下游以为解析成功。
- 真实性等级：L2（LLM 成功时）/ 失败被掩盖时对外像 L2、实际 L1
- 存在的问题：失败不进入 `error_log`。兜底 spec 的 `actions: ["move", "jump"]` 与用户原文可无关（`requirement_analyzer/__init__.py` L146–L180）。
- 问题产生的原因：节点把“阶段名”当成“阶段成功”。
- 需要怎样修改：兜底时写 `game_spec_source: "keyword_fallback"`，节点返回 `error_log`。下游禁止把兜底 spec 当成已确认设计。
- 修改后的验收标准：断网夹具下 state 含 `game_spec_source=keyword_fallback`，且 API 业务成功为 false 或明确降级标志。
- 优先级：P1
- 启用：默认启用

## 5. GameDesigner

- 功能名称：Game Design Model
- 相关文件和函数：`GameDesignerAgent.generate_design_model` / `_fallback_gdm` / `_normalize_gdm`
- 实际调用链：有 `game_spec` 时先 `generate_design_model_from_spec`；失败再走需求 LLM；再失败 `_fallback_gdm`。Prompt：`config/prompts/game_designer_system.txt`（经 `BaseAgent.get_prompt_template` 拼接 `global_system.txt`）。
- 当前真实实现情况：这是主链上最实的一次模型调用。`_normalize_gdm` 会在 LLM 漏掉 `code_modules` 时按实体角色**合成** PlayerController / EnemySystem 等模块（`game_designer/__init__.py` L205–L268）。下游 Planner 只看这些模块。
- 真实性等级：L2
- 存在的问题：合成模块与用户句子可以不一致，但没有 `gdm_source` 字段。关键词兜底默认 `genre=platformer`（L278–L279），会锁死后面的场景模板。
- 问题产生的原因：为了让流程永远有 GDM。
- 需要怎样修改：区分 `llm` / `synthesized_modules` / `keyword_fallback`。兜底 GDM 不得静默当作设计完成。
- 修改后的验收标准：单元测试用固定 LLM 假响应（测试替身只允许出现在测试里）断言模块来自响应；断网时期望 `gdm_source=keyword_fallback` 且任务计划带同一标记。
- 优先级：P1
- 启用：默认启用

## 6. Planner

- 功能名称：任务计划
- 相关文件和函数：`PlannerAgent.plan`（`planner/__init__.py` L96–L161）、`_plan_from_gdm`（L193–L298）、`_plan_with_llm`（L319+）
- 实际调用链：GameDesigner 几乎总是给出 GDM（含兜底）。`plan()` 在 GDM 存在时直接 `_plan_from_gdm` 并 return，**不调用**已创建的 `self.llm`。模板匹配和 LLM 规划只在没有 GDM 时发生。
- 当前真实实现情况：任务图是确定性的：每个 `code_module` 一条任务，再强制加场景任务、文档任务，有音频字段再加音频任务。品类提示来自 `genre_specs.match_genre`，不来自模型。
- 真实性等级：L2（确定性拆任务）
- 存在的问题：对外配置了 `llm.models.planner` 与 `planner_system.txt`，默认执行链用不到。文档任务 `type=documentation` 会被代码节点标完成，产物是 `docs/<id>.md` 占位（见第 8 节）。`acceptance_criteria` 没有任何节点读取。
- 问题产生的原因：GDM 优先被写成短路，LLM 规划变成死分支。
- 需要怎样修改：要么删除 LLM 规划分支与对应模型配置，把 Planner 标成规则引擎；要么在 GDM 只含合成模块时强制走 LLM 规划。验收标准必须被下游读取，读不到就不要生成该字段。
- 修改后的验收标准：对含 GDM 的 state 打桩，断言 `llm.chat` 调用次数与文档声明一致（0 或 1，不能是“配置了却永远 0”还不说明）。
- 优先级：P1
- 启用：默认启用（LLM 分支未接入默认链）

## 7. Orchestrator

- 功能名称：任务调度
- 相关文件和函数：`OrchestratorAgent.execute` / `get_next_task`；图节点 `_orchestrator_node`（L536–L547）
- 实际调用链：节点只转发 `orchestrator.execute`。选择第一条 `pending` 且依赖已 `completed` 的任务，写入 `current_task_id`。没有 LLM 调用。`orchestrator_system.txt` 读入 `self.orchestrator_prompt` 后从未发送（`orchestrator/__init__.py` L27–L28、L42–L65）。`assigned_agent` 不参与选择。
- 当前真实实现情况：作为 FIFO+依赖的调度器是真的。作为“编排 Agent”没有模型决策，也不把任务标成 `in_progress`。
- 真实性等级：L2（调度）/ 若按 Prompt 中的 13 步编排宣传则是 L0
- 存在的问题：依赖未满足时会继续往后扫。文档任务和音频任务 `dependencies=[]`，可能插在尚未完成的代码任务之前执行（`_plan_from_gdm` L260–L275 与 `get_next_task` L81–L95）。
- 问题产生的原因：调度扫描的是“列表中第一条就绪任务”，无阶段屏障。
- 需要怎样修改：文档/音频任务依赖全部代码与场景任务。删掉未使用的编排 Prompt，或真正把它发给模型并让模型输出只影响白名单字段。独立 Agent 可以保留，但应改名为调度器；没有第二套调度策略，不需要再包一层 LLM。
- 修改后的验收标准：任务列表中文档任务排在场景之前且依赖为空时，场景完成前文档任务状态保持 pending。
- 优先级：P1
- 启用：默认启用

## 8. CodeGenerator

- 功能名称：GDScript 生成
- 相关文件和函数：`CodeGeneratorAgent.generate` / `_try_template_code` / `_try_component_template` / `_generate_game_code` / `_fallback_generate` / `run_pipeline`
- 实际调用链：`template_first` 默认 True（`code_generator/__init__.py` L210–L212）。顺序是整机模板 → 组件模板 `match_component` → LLM → 按任务名硬编码玩家/敌人/金币脚本。非代码任务返回 `docs/<task_id>.md`（L186–L190）并在 pipeline 里标完成（L788–L794）。
- 当前真实实现情况：LLM 路径存在且会 `llm.chat`。默认平台跳跃类任务名（“实现PlayerController”）会命中组件模板，不打模型。LLM 失败时 `_fallback_generate` 仍返回可解析的 GDScript，pipeline 将其标为完成。
- 真实性等级：L2（模板或 LLM 都会写出脚本）
- 存在的问题：完成状态在审查之前写入（`run_pipeline` L796–L797）。空产物也标完成（L776–L784）。硬编码 `_generate_godot_generic` 的函数体是 `pass`（L741–L752）。向量检索失败被吞掉（L442–L443），不影响结果。
- 问题产生的原因：曾经空产物导致编排死循环，修复方式是“一律标完成”。
- 需要怎样修改：`completed` 只允许来自“文件已写入且 Godot `check_scripts` 无错误”。模板命中写入 `generation_source=component_template|llm|hardcoded_fallback`。硬编码 `pass` 脚本不得标完成。
- 修改后的验收标准：强制 LLM 抛错且任务名不匹配模板时，任务状态为 failed，产物元数据含 `hardcoded_fallback`，工作流业务成功为 false。
- 优先级：P0
- 启用：默认启用

## 9. SceneGenerator 与 Scene IR

- 功能名称：场景中间表示与 `.tscn`
- 相关文件和函数：`SceneGeneratorAgent._generate_scene_description`；`scene_ir.SceneIR`；`scene_ir_to_desc.ir_to_scene_description`；`GodotSceneBuilder.build_tscn`；`scene_asset_wiring.build_production_tscn`。仓库中**没有** `TscnWriter` 类。
- 实际调用链：图内 `TaskType.SCENE` → `_run_scene_task` → `_run_scene_generation` → `scene_generator.execute`。生成顺序：品类模板（Level 1）→ LLM IR（Level 2）→ `default_scene_ir`（Level 3）→ 硬编码平台场景（Level 4）。`scene_templates.match_template` 在 `genre` 属于 `GENRE_SPECS` 时直接返回该品类（`scene_templates.py` L168–L175）。GameDesigner 兜底和多数 LLM GDM 都会带 `platformer` 等已注册品类，因此 **Level 2 的 LLM 场景在默认链上经常不会执行**。
- 当前真实实现情况：IR 是 Pydantic 模型，非法枚举被改写成默认值（例如未知 role → `decoration`，`scene_ir.py` L179–L184），不是拒绝。转换层把 IR 变成 scene description，`build_tscn` 会写节点、子资源和脚本 `ext_resource`。`scene_to_godot.write_project` 能写运行时脚本和工程，但全仓库生产调用点为零，只被测试调用。
- 真实性等级：L2（能写出场景文本）
- 存在的问题：`auto_build_scene` 在 Agent 里默认 False（`scene_generator/__init__.py` L28），`config.yaml` 没有 `godot` 段。场景任务在 `skipped` 时仍标 `completed`（`_run_scene_task` L436–L441，仅 `error` 算失败）。`execute` 写盘成功时 `compile_status` 固定 `"skipped"`（L147）。不调用 Godot 加载 `.tscn`。
- 问题产生的原因：场景“生成”与“引擎加载”被拆开，完成态绑在描述 JSON 上。
- 需要怎样修改：场景任务完成条件改为 `scenes/main.tscn` 存在且 Godot 能加载。校验失败的 IR 要报错，不要改成别的 role 再当成功。`write_project` 若不再使用，标为遗留并停止在文档中当作主路径。
- 修改后的验收标准：品类为 `platformer` 时日志/元数据证明走了模板；另造一个不在 `GENRE_SPECS` 的 genre 才允许出现 LLM IR 调用。Godot 打开 `main.tscn` 的退出码进入场景任务状态。
- 优先级：P0
- 启用：描述生成默认启用；落盘取决于 `auto_build_scene` 与后续 Godot 阶段

## 10. CodeReviewer

- 功能名称：代码审查
- 相关文件和函数：`CodeReviewerAgent.review`（`code_reviewer/__init__.py` L32–L82）
- 实际调用链：`run_pipeline` Phase 2。`agents.code_reviewer` 在 `config.yaml` 中不存在，因此 `fast_mode` 默认 True，`llm_review` 默认 False。默认只扫描 `TODO`、`pass\n`、是否出现 `extends`/`class_name`。
- 当前真实实现情况：静态检查会跑，并影响 `needs_refactor`。分数是 `100 - len(issues) * 5`，可为负，且下游不使用该分数做门禁。LLM 审查函数存在，默认关闭；失败返回 `[]`（L113–L115）。
- 真实性等级：L1
- 存在的问题：不检查逻辑、信号、节点路径、与 GDM 的一致性。Prompt `reviewer_system.txt` 默认不发送。
- 问题产生的原因：成本开关的默认值把深度审查关掉，类名仍叫审查 Agent。
- 需要怎样修改：默认至少做 GDScript 解析（Godot `check_scripts` 或等价解析器）。LLM 审查保持可选，但关闭时接口名称改为静态检查。`passed=False` 时任务不得为 completed。
- 修改后的验收标准：缺少 `extends` 的脚本导致任务 failed；含合法 `extends` 但 Godot Parse Error 的脚本同样 failed。
- 优先级：P0
- 启用：默认启用（仅静态）；LLM 审查未启用

## 11. Refactor

- 功能名称：重构
- 相关文件和函数：`RefactorAgent.refactor`（`refactor/__init__.py` L30–L61）
- 实际调用链：仅当审查 `needs_refactor` 时由 pipeline 调用。`fast_mode` 默认 True，函数直接返回原列表。关掉 fast_mode 后也只给 metadata 加 `refactored: True`，`content` 原样拷贝。没有 LLM，尽管 `config.yaml` 有 `llm.models.refactor`。
- 当前真实实现情况：不修改代码。
- 真实性等级：L1
- 存在的问题：独立 Agent 没有独立行为。保留它只增加一条调用和一份 Prompt（`refactor_system.txt` 未被这个类读取）。
- 问题产生的原因：从 CodeGenerator 拆类时留下占位。
- 需要怎样修改：删除该 Agent，或实现真正改写并在 Godot 复检后才写回。在实现前，API 列表和文档不得出现“重构 Agent 已完成”。
- 修改后的验收标准：输入含一条可自动修复的风格问题，输出 `content` 与输入不同，且复检问题消失。做不到就不要保留模块。
- 优先级：P1
- 启用：默认启用但空转；非 fast_mode 仍无行为

## 12. TestGenerator

- 功能名称：GUT 测试
- 相关文件和函数：`TestGeneratorAgent.generate_tests`（`test_generator/__init__.py` L31–L75）
- 实际调用链：pipeline Phase 4，默认 `test.enabled` 缺省为 True。只给带 `class_name` 的 `.gd` 生成 `*_test.gd`。内容含 `assert_true(true, "占位测试")`。不启动 Godot，不写 `state.test_report`。`GameDevState.test_results` / `test_report` 无生产写入点。
- 当前真实实现情况：生成文本文件。测试不会执行，也不会失败。
- 真实性等级：L1
- 存在的问题：占位断言恒真。没有 `class_name` 的脚本被静默跳过。
- 问题产生的原因：注释写明“Godot 未运行时只生成不执行”，默认配置也从未执行。
- 需要怎样修改：没有 GUT 运行器就不要默认生成测试，也不要计入“测试通过”。若保留，必须调用 Godot 跑 GUT，并把失败用例写入 `test_report`，失败则任务 failed。
- 修改后的验收标准：故意语法错误的被测脚本使 GUT 进程非零，`test_report.failed >= 1`，工作流业务成功为 false。
- 优先级：P1
- 启用：默认启用（只生成占位文件）

## 13. Debugger

- 功能名称：自动修复
- 相关文件和函数：`DebuggerAgent.submit_feedback` / `_fix_fallback`；调用点：`run_pipeline`、`_gd_guard_scan`、`_godot_compile_loop_headless`、`_runtime_smoke_test`、`_playtest`
- 实际调用链：有错误列表时 `llm.chat`，`parse_code_response` 成功就把 `fix_history[].success = True`（`debugger/__init__.py` L141–L147），此时尚未复检。解析失败或异常走 `_fix_fallback`，`success: False`，不改代码。
- 当前真实实现情况：LLM 修复调用是真的。复检只存在于冒烟/试玩/gd-guard 的调用方，且编译闭环调用方未接入主路径（见第 16 节）。pipeline 内的修复没有第二次审查。
- 真实性等级：L2（会改 `code_generated`）/ 闭环 L1
- 存在的问题：`success` 表示“解析出了代码块”，不表示“错误消失”。
- 问题产生的原因：修复记录写在复检之前。
- 需要怎样修改：`success` 仅由复检函数写入。复检失败保持 `success: false` 并保留 diff。
- 修改后的验收标准：给一个 Godot 可复现的 Parse Error，修复后脚本仍有该错误时，历史记录 `success` 为 false，且 `runnable` 不为 true。
- 优先级：P0
- 启用：默认启用（仅当上游放进 `error_log`）

## 14. MainReviewer

- 功能名称：最终门禁
- 相关文件和函数：`MainReviewerAgent.final_check`（`main_reviewer/__init__.py` L32–L73）
- 实际调用链：pipeline 最后一步。检查 TODO、`pass\n`、GDM 五个字段、实体是否为空。`final_check.llm_review` 默认 False。返回值写入 `final_review_result`，`run_pipeline` 不读取 `passed`，任务状态已经是 completed。
- 当前真实实现情况：能产生 warnings。不能阻止完成，不能阻止 API `success=True`。
- 真实性等级：L1
- 存在的问题：名为门禁，没有门。
- 问题产生的原因：拆分 Agent 时保留了返回结构，没有接到路由。
- 需要怎样修改：`passed=False` 时把当前任务标 failed，`is_complete` 不得为 True，API 业务成功为 false。LLM 审查继续可选。
- 修改后的验收标准：GDM 缺 `win_conditions` 时同步接口业务失败，响应含该 warning。
- 优先级：P0
- 启用：默认启用（不拦截）

## 15. Reflector

- 功能名称：反思 Agent
- 相关文件和函数：`config.yaml` `llm.models.reflector`（L102–L106）。`src/agents/reflector/` 不存在。`docs/DESIGN_INTENT.md` 记录该类已删除。全仓库 Python 无 `Reflector` 类。
- 实际调用链：无。
- 当前真实实现情况：只剩模型配置项。
- 真实性等级：L0
- 存在的问题：配置暗示存在第 11 个会调用模型的角色。
- 问题产生的原因：拆分时删除了源文件，配置和设计文档残留。
- 需要怎样修改：删除 `llm.models.reflector`。文档标明已删除。不要重新加一个只写日志的反思类。
- 修改后的验收标准：`rg Reflector src` 无类定义；配置无 reflector 模型段。
- 优先级：P2
- 启用：已废弃 / 未接入

## 16. Godot 引擎集成

- 功能名称：编译、加载、运行
- 相关文件和函数：`GodotCompiler.compile_project`、`GodotEditor.check_scripts`、`GodotEditor.import_files`、`GodotRuntimeSmoke.run_scene`；`workflow._try_godot_pipeline_headless`；`workflow._godot_compile_loop`（仅定义）
- 实际调用链：主路径 `_phase_godot` 在场景状态为 `None/pending/skipped` 时调用 `_try_godot_pipeline`，其中 headless 实现**只校验一轮，注释写明不做自动修复**（`workflow.py` L1392–L1394）。带修复循环的 `_godot_compile_loop` 在 `src/` 内无调用方，仅 `tests/unit/test_headless_compile.py` 直接调用。
- 当前真实实现情况：`import_files` 真写磁盘。`compile_project` 调用 `godot --headless --check-only` 并同时看退出码与 stderr。主路径用的是 `check_scripts`：命令为 `godot --headless --script res://addons/gameforge/syntax_check.gd`。该函数**不会**把 `addons/gameforge/syntax_check.gd` 拷进目标工程（截图路径会拷 `screenshot_scene.gd`，`GodotEditor.render_screenshot_frame` L467–L481）。成功条件是解析出的 error 列表为空，**不看退出码**（`engine/godot/__init__.py` L255–L256）。`GodotHttpClient` / `GodotWsClient` 已从 `src/engine/godot/` 删除。
- 真实性等级：写盘 L2；“编译成功”在检查脚本缺失时为 L1；修复闭环未接入
- 存在的问题：检查脚本不在工程内时，Godot 的报错文本若不含 `Failed to load script`，`_parse_headless_errors` 得到空列表，事件仍是“编译成功”。运行成功与编译成功被同一 `compile_result.status=success` 词共用，但 `check_scripts` 不运行主场景。
- 问题产生的原因：校验器脚本依赖工程内插件目录，拷贝步骤只做在截图/预览/试玩，没做在语法检查。
- 需要怎样修改：`check_scripts` 开始前复制 `syntax_check.gd`。退出码非 0 或缺少 `GFCHECK_OK/GFCHECK_FAIL` 行视为失败。主路径若需要修复，调用已有的 `_godot_compile_loop_headless`，而不是保留死函数。
- 修改后的验收标准：空白新工程上跑检查，日志可见目标脚本被 ResourceLoader 加载；引擎返回非 0 时 state 编译状态为 error。修复循环测试断言同一错误字符串在复检输出中消失后才为 success。
- 优先级：P0
- 启用：有 `GODOT_EDITOR_PATH` 或 `godot.editor_path` 时启用；配置文件未默认给出路径

## 17. 运行时冒烟与试玩

- 功能名称：可运行 / 可玩
- 相关文件和函数：`GodotRuntimeSmoke.run_scene`（`runtime_smoke.py` L173–L200）；`_runtime_smoke_test`；`_playtest`；`config.yaml` `playtest.enabled: false`、`visual_review.enabled: false`
- 实际调用链：验证阶段总是调用冒烟。`scene_path` 为空则 `runnable: None`。引擎不可用且 `skip_when_unavailable` 默认 True 时，返回 `runnable=True`，注释写着“降级为通过”（`runtime_smoke.py` L193–L200）。工作流把该值写入 `state["runnable"]`，为 True 时烘焙配方（`workflow.py` L1794–L1795）。试玩默认不跑。
- 当前真实实现情况：引擎存在时，冒烟是真子进程，退出码和 stderr 解析是真的（L257–L258），失败会把片段交给 Debugger 再跑，最多额外 2 轮。这是目前唯一默认开启、且会复检的修复环。试玩和视觉审查代码存在，默认关闭。
- 真实性等级：引擎可用时冒烟 L2，接近 L3；引擎不可用时 L1 伪通过。试玩默认 L0（未启用）
- 存在的问题：跳过被记成通过，并可能写入“已验证配方”。
- 问题产生的原因：为了无 Godot 的 CI 不失败，把跳过映射成 `runnable=True`。
- 需要怎样修改：跳过时 `runnable=None`，`skipped=True`。禁止烘焙。API 与配方完成事件使用这个三态。
- 修改后的验收标准：`editor_path` 指向不存在文件时，state.runnable 为 null，配方库文件数不增加，接口业务成功为 false。
- 优先级：P0
- 启用：冒烟默认启用；试玩/视觉审查可选且默认关

## 18. 自动修复闭环（汇总）

- 功能名称：错误 → 分析 → 改文件 → 再编译 → 再测试 → 判定
- 相关文件和函数：见第 13、16、17 节
- 实际调用链：gd-guard 有一轮重写再扫描，但异常 `except: pass` 且失败开放（`workflow.py` L223–L225）。编译修复环未挂到 `_phase_godot`。冒烟修复环会重跑。pipeline 内 Debugger 不重跑审查。
- 当前真实实现情况：不存在一条默认路径满足 L3 定义。
- 真实性等级：L1（整体）/ 冒烟子路径在引擎可用时 L2
- 存在的问题：多套修复入口，成功语义不一致。
- 问题产生的原因：修复从 CodeGenerator 拆出后，复检留在部分调用方。
- 需要怎样修改：单一函数 `apply_fix_and_recheck(source)`：写盘、调用对应检查器、用检查器结果写 `success`。
- 修改后的验收标准：四类来源（guard、compile、smoke、playtest）各自有一条失败夹具，修复无效时 `success` 全为 false。
- 优先级：P0
- 启用：部分默认、部分死代码、试玩默认关

## 19. Message Bus

- 功能名称：Agent 间发布订阅
- 相关文件和函数：`src/core/state/bus.py` `publish` / `messages_for` / `latest`；`GameDevState.message_bus` reducer `append_to_bus`
- 实际调用链：`messages_for` 的唯一业务调用在 `src/api/main.py` `debug_feature`（L769–L804），且生产环境 404。没有任何 Agent 调用 `publish()` 或 `messages_for()`。UI/音频返回的 `message_bus` 元素字段是 `type/agent/data`（`ui_generator/__init__.py` L189–L199，`audio_generator/__init__.py` L151–L158），与总线要求的 `topic/from/to/content` 不一致，即使有人按 topic 订阅也读不到。
- 当前真实实现情况：reducer 能把列表接上。没有协作行为。
- 真实性等级：L1
- 存在的问题：增加 state 字段和调试端点，不改变任何下游决策。
- 问题产生的原因：总线先于订阅者落地。
- 需要怎样修改：删除总线，或让审查失败时 `publish("replan")` 且 Planner/Orchestrator 在 `execute` 开头 `messages_for` 并改变任务图。在有订阅者之前不要把它列入能力清单。
- 修改后的验收标准：集成测试里一条审查失败消息导致任务图新增或重排一条任务；删除发送方后该重排不发生。
- 优先级：P1
- 启用：未接入执行链路（调试端点仅非生产）

## 20. 量化评测

- 功能名称：`run_evaluation` 与产物评测
- 相关文件和函数：`src/eval/metrics/__init__.py` `run_evaluation`；`src/eval/artifacts.py` `evaluate_run`；`workflow._post_process` L1636–L1665
- 实际调用链：每次生成结束后 `run_evaluation`。`compile_success_rate` 只检查括号数量和 Tab/空格混用（L205–L225），不调用 Godot。无 `.gd` 时编译分 100（L97–L98）。`code_quality_score` / `naming_convention_score` 只对 **`.cs`** 聚合（L301–L316），GDScript 工程这两项缺失。无修复历史时修复效率 100（L263–L264）。任务完成率等于状态字段里 `completed` 的比例，而该字段在占位文档上也会被写成 completed。`evaluate_run` 会读 `runtime_smoke.json` 等证据，缺失记 skipped 且不进总分，这段是诚实的；它只在 `_playtest` 里调用（`workflow.py` L1206–L1212），而 playtest 默认关闭，所以默认生成**不会**走这段。
- 当前真实实现情况：默认报告是文本启发式分数。它不能独立证明游戏可编译或可玩。
- 真实性等级：默认指标 L1；产物评测实现 L2 但默认不运行
- 存在的问题：`godot_compatibility` 用 `100 - 10*错误数`（workflow L1653）也不跑引擎。仪表盘只是把这些数字渲染成 HTML。
- 问题产生的原因：评测写于 Unity/C# 时期（`.cs` 分支），Godot 化后未改指标，又把“无数据”定义成满分。
- 需要怎样修改：删除无 `.gd` 时的 100 分和无修复时的 100 分。编译分只来自 `check_scripts` 的退出码。质量分扫描 `.gd`。产物评测移入 `_phase_verify`，与 playtest 开关脱钩。
- 修改后的验收标准：同一份括号匹配但 Godot Parse Error 的脚本，`compile_success` 为 0。空工程总分不是 100。
- 优先级：P0
- 启用：`run_evaluation` 默认启用；`evaluate_run` 仅试玩开启时启用

## 21. 记忆、向量库、MCP 引擎占位

- 功能名称：记忆 / RAG / MCP 场景与冒烟工具
- 相关文件和函数：`MemoryManager.get_context_for_agent`（仅定义，无调用方）；`_phase_memory` 只 `load`（workflow L1895–L1897）；`CodeGenerator` 读 `state["_memory_context"]`，主路径无人赋值。`vector_store.search_similar_code` 在 Qdrant 不可用时返回 `[]`。`mcp/servers/engine_server.py` `_build_scene` 返回 `status: success` 与 `"Scene build placeholder"`（L205–L212）；`_run_smoke_test` 在 `editor.validate()` 通过后返回 `status: success` 与 `"Smoke test placeholder"`（L215–L230），不调用 `runtime_smoke.py`。
- 当前真实实现情况：记忆文件能追加 JSON。检索不进入提示词。MCP 的编译和截图工具会调用真实编辑器方法；场景构建和冒烟工具返回成功占位。
- 真实性等级：记忆 L1；向量库可选 L2（服务在时）；MCP 场景/冒烟 L1
- 存在的问题：占位工具的 `status=success` 会被当成引擎已跑过。
- 问题产生的原因：服务器先暴露工具名，实现留了注释。
- 需要怎样修改：占位工具返回 `status: not_implemented`，HTTP/MCP 层映射为错误。记忆要么注入提示词并在测试里断言提示词含上次错误，要么不要在架构图中画“记忆驱动生成”。
- 修改后的验收标准：调用 MCP `build_scene` 得到非成功状态且磁盘无新 tscn；调用真实 `check_scripts` 工具仍返回引擎 stderr。
- 优先级：P1
- 启用：MCP `config.yaml` `mcp.enabled: true`；向量库随 Qdrant 可选；记忆默认启用但不影响生成

## 22. 不应再宣传为已完成的清单

下列项当前是 L0 或 L1，文档和 `/api/v1/agents` 描述不得写成已完成能力：

| 功能 | 等级 | 原因 |
| --- | --- | --- |
| Reflector | L0 | 源码已删除 |
| Refactor 改写代码 | L1 | 默认直接返回输入 |
| GUT 测试执行 | L1 | 恒真断言，不运行 |
| MainReviewer 门禁 | L1 | 不改变任务状态 |
| CodeReviewer LLM 审查 | L1 | 默认关闭，失败变空列表 |
| Message Bus 协作 | L1 | 无订阅者 |
| 编译错误自动修复闭环 | L1 | 函数未被主流程调用 |
| 默认可玩验收 | L1 | playtest 默认关；无引擎时冒烟可记通过 |
| 默认评测分数 | L1 | 括号匹配、`.cs` 质量分、无数据满分 |
| Orchestrator 的 13 步模型编排 | L0 | Prompt 未发送 |
| Planner 默认 LLM 规划 | L0（相对默认链） | 有 GDM 时短路 |
| HTTP 8765 / WebSocket 8766 | 已删除 | `src` 中无客户端；README 与 `CLAUDE.md` 仍列出文件 |

可以保留为真实能力（L2，仍不是 L3）的部分：GameDesigner 的 LLM JSON、规则 Planner、依赖调度、组件模板 GDScript、Scene IR → `build_tscn` 文本、`import_files` 写盘、引擎存在时的冒烟子进程、gd-guard 扫描（二进制存在时）、UI 生成器从 GDM 确定性写 Control 节点（本报告不把它算进十个核心 Agent，它不调用 LLM，`ui_generator/__init__.py` L127–L128）。

## 23. 审计结论

GameForge 今天是一条**会跑完的 Godot 草稿流水线**。设计模型和部分代码/场景来自模板与关键词，失败被标成完成或跳过，分数和 `success` 不代表引擎结果。在把第 16、17、8、10、14、20 节的 P0 项改到“引擎输出决定状态”之前，不应对外声称自动审查、自动重构、自动测试、自动修复闭环或可玩验收已经完成。
