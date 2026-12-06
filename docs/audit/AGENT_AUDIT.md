# Agent 独立审计

审计日期：2026-12-02  
范围：用户点名的 10 个 Agent，外加 Reflector，以及主图里实际存在、但不在点名列表中的 RequirementAnalyzer。  
判定规则：继承 `BaseAgent` 只说明有 `execute`、日志和 Prompt 读取。下面每条都核对了 LLM 调用点、输入是否来自上游 state、输出是否被下游读取。

Prompt 装载的统一行为在 `BaseAgent.get_prompt_template`（`src/agents/base.py` L101–L133）：读取 `config/prompts/<name>.txt`，再前置 `global_system.txt`。文件缺失时返回空串，调用方通常退回内置字符串或跳过 LLM。

LLM 客户端：`get_llm_client`（`src/utils/llm_client.py`）。`GAMEFORGE_LLM_STUB=1` 时返回 `StubLLMClient`，`chat` 立即抛 `LLMStubUnavailable`（L633–L637）。这是测试/离线开关，不是生产 Mock 客户端。生产路径使用 `AsyncOpenAI`。`src/adapters/mock_client.py` 的 `LocalMockClient` 只通过 `create_client("mock")` 使用，Agent 默认不走适配器工厂。

## 总表

| Agent | 图节点 | 默认会调用 LLM | 下游是否读其业务结论 | 等级 | 接入 |
| --- | --- | --- | --- | --- | --- |
| RequirementAnalyzer | 是 | 是 | GameDesigner 读 `game_spec`；失败被节点吞掉 | L2 | 默认 |
| GameDesigner | 是 | 是 | Planner 读 GDM 并短路 LLM | L2 | 默认 |
| Planner | 是 | 默认否 | Orchestrator 读 `task_plan` | L2 规则 / LLM 分支未走 | 默认 |
| Orchestrator | 是 | 否 | 只提供 `current_task_id` | L2 调度 | 默认 |
| CodeGenerator | 是 | 模板未命中时 | 写 `code_generated`，后段写盘 | L2 | 默认 |
| SceneGenerator | 否（由代码节点分流） | 品类命中模板时否 | `.tscn` 或描述 JSON | L2 | 默认 |
| CodeReviewer | 否（pipeline 内） | 默认否 | `needs_refactor` 触发空重构 | L1 | 默认 |
| Refactor | 否 | 否 | 不改内容 | L1 | 默认空转 |
| TestGenerator | 否 | 否 | 不写 `test_report`，不运行 | L1 | 默认 |
| Debugger | 否 | 有错误列表时 | 覆盖 `code_generated`；`success` 过早 | L2 改写 / 非 L3 | 有错误时 |
| MainReviewer | 否 | 默认否 | 返回值不拦截完成 | L1 | 默认 |
| Reflector | 否 | 否 | 无类 | L0 | 已删除 |

## RequirementAnalyzer

- 功能名称：需求解析
- 相关文件和函数：`src/agents/requirement_analyzer/__init__.py` `execute` L23、`analyze` L38、`_fallback_spec` L146。图节点 `GameDevWorkflow._requirement_analyzer_node` L337。
- 实际调用链：`llm.chat` 两次机会（主提示 + 更严的重试，L67–L93）。Prompt 是类内字符串，不是 `config/prompts` 文件。
- 输入数据来源：`state.project_context.requirements` 与 `engine`。
- 输出数据结构：`{"game_spec": dict, "current_phase": "requirement_analyzed"}`。合法条件只要求存在 `game` 或 `genre`（`_is_valid_spec` L107–L109）。
- 输出是否经过校验：字段缺省被 `_normalize_spec` 填上，不拒绝过宽的 spec。
- 是否真正执行了职责：LLM 可用时会把自然语言收成 JSON，这一点是真的。
- 是否影响下游决策：GameDesigner 看到 `game_spec` 就改走 `generate_design_model_from_spec`。节点捕获异常后不返回 spec（L348–L350），下游退回原始需求，阶段名仍是已解析。
- 失败时是否正确处理：Agent 内部会兜底；**图节点把异常变成成功阶段**。
- 真实性等级：L2
- 存在的问题：阶段名与数据来源脱节。
- 问题产生的原因：节点 `except` 只为了不让整图崩溃。
- 需要怎样修改：异常和兜底都写入 `error_log` 与 `game_spec_source`。
- 修改后的验收标准：见功能总报告第 4 节。
- 优先级：P1
- 启用：默认启用

## GameDesigner

- 功能名称：游戏设计
- 相关文件和函数：`src/agents/game_designer/__init__.py` `execute` L30、`generate_design_model` L57、`generate_design_model_from_spec` L108、`_normalize_gdm` L160、`_fallback_gdm` L274。
- Prompt 文件：`config/prompts/game_designer_system.txt`。
- LLM 调用位置：`self.llm.chat` L71 与 L85（需求路径），L121 与 L135（spec 路径）。
- 输入数据来源：`game_spec` 或 `project_context.requirements`。spec 路径失败返回 None，再走需求 LLM（`execute` L40–L47）。
- 输出数据结构：字典，经 `_normalize_gdm` 补 `entities`、`code_modules`、`win_conditions` 等。缺模块时按角色合成标准模块（L207–L268）。
- 输出是否经过校验：只检查 JSON 里是否出现 `game_title/genre/core_loop/entities` 之一（L82）。没有独立 schema 拒绝未知结构。`src/core/gdm.py` 的 `as_item_list` 只做条目形态归一。
- 是否真正执行了职责：会请求模型并解析 JSON。失败时关键词 GDM 仍以 `current_phase=design_complete` 返回（L52–L55），与 LLM 成功同一形状。
- 是否影响下游决策：Planner `_plan_from_gdm` 完全由该字典决定任务。合成的 `code_modules` 决定后续生成哪些脚本。
- 失败时是否正确处理：记录日志后仍交付兜底 GDM，图节点只在抛异常时写 `error_log`（workflow L360–L361）。兜底不抛异常。
- 真实性等级：L2
- 存在的问题：兜底与成功不可区分。合成模块会让 Planner 看起来“理解了玩法”。
- 问题产生的原因：保证下游永远有 GDM。
- 需要怎样修改：增加 `gdm_source`。关键词兜底不得使用 `design_complete`。
- 修改后的验收标准：断网运行后 `current_phase != design_complete` 或 `gdm_source=keyword_fallback`，且该标记出现在评测输入里。
- 优先级：P1
- 启用：默认启用

## Planner

- 功能名称：计划
- 相关文件和函数：`src/agents/planner/__init__.py` `plan` L96、`_plan_from_gdm` L193、`_plan_with_llm` L319、`_fallback_parse_document` L514、`match_template` L34。
- Prompt 文件：`config/prompts/planner_system.txt`。仅 `_plan_with_llm` 使用。
- LLM 调用位置：`_plan_with_llm` 内。`plan()` 在 GDM 非空时于 L137–L142 返回，到不了 LLM。
- 输入数据来源：`state.game_design_model`。品类来自 `genre_specs.match_genre(requirements)`，失败则 `roll_concept(hash(requirements))`（L107–L131），与模型无关。
- 输出数据结构：`tasks[]`（id、type、dependencies、assigned_agent、output_files、acceptance_criteria）加 `asset_plan`。`asset_plan.assets[].asset_id` 恒为空字符串，warnings 写明待补全（L163–L172）。没有任何后续 Agent 读取 `asset_id` 并填实。
- 输出是否经过校验：无 schema。空任务列表时 `execute` 返回 error（L86–L88），但图节点调用的是 `plan()` 不是 `execute()`（workflow L367）。`plan()` 在无 GDM 且 LLM 失败时仍可能返回兜底任务。
- 是否真正执行了职责：拆任务是真的、规则是确定的。它不“理解文档”，只投影 GDM。
- 是否影响下游决策：Orchestrator 的唯一输入就是这份列表。`acceptance_criteria` 无读取方。
- 失败时是否正确处理：图节点异常会写 `error_log`（workflow L382–L383）。GDM 路径本身很少失败。
- 真实性等级：L2（规则投影）
- 存在的问题：模型配置、Prompt、模板库 `config/templates/godot_*.json` 在默认链是死代码。资源计划是空 id 占位。
- 问题产生的原因：GDM 短路写在 LLM 之前，而 Designer 保证有 GDM。
- 需要怎样修改：文档改为“GDM 投影器”。删除或接通 LLM 分支，二选一。空 `asset_id` 不要叫资源计划。
- 修改后的验收标准：默认平台需求下 `llm.chat` 对 planner 客户端调用次数为 0，且产品说明与此一致；若产品要求 LLM 规划，则该次数为 1 且任务文本含模型输出中的模块名。
- 优先级：P1
- 启用：默认启用（规则）；LLM 未接入默认链

## Orchestrator

- 功能名称：编排
- 相关文件和函数：`src/agents/orchestrator/__init__.py` `execute` L42、`get_next_task` L67、`progress_message` L115。
- Prompt 文件：`config/prompts/orchestrator_system.txt` 加载到属性后无引用（L27–L28）。
- LLM 调用位置：无。`config.yaml` 仍有 `llm.models.orchestrator`。
- 输入数据来源：`state.task_plan` 的 `status` 与 `dependencies`。
- 输出数据结构：无任务时 `{is_complete: True, current_phase: workflow_complete}`；有任务时 `{current_task_id, current_phase: task_assigned}`。不返回被选中的 `assigned_agent`。
- 输出是否经过校验：不检查任务类型是否合法。
- 是否真正执行了职责：选择下一条依赖已满足的 pending 任务，这是真的。它不做流程设计，也不监控质量。
- 是否影响下游决策：`current_task_id` 决定 `CodeGenerator._get_current_task`。路由 `_route_after_code_generator` 只看 `is_complete`。
- 失败时是否正确处理：依赖永远无法满足时返回完成（L56–L60），失败任务不会被重试，因为扫描条件是 `pending`（L82）。失败因而被当成“没有剩余工作”。
- 真实性等级：L2（调度器）
- 存在的问题：独立 Agent 的价值只是把 40 行扫描从 workflow 挪走。Prompt 与模型配置是 L0。没有必要保留“编排模型”这一说法。类可以留下当纯函数，也可以内联回图节点。
- 问题产生的原因：注释 L539–L542 说明这里曾经有第二份重复实现，合并后 Agent 变成薄转发。
- 需要怎样修改：失败任务必须阻止 `is_complete`。删除未发送的 Prompt，或实现一个真正改变任务图的决策并配测试。
- 修改后的验收标准：一条 `failed` 任务存在时 `is_complete` 为 false，API 业务成功为 false。
- 优先级：P0（完成条件）/ P2（删除空 Prompt）
- 启用：默认启用

## CodeGenerator

- 功能名称：代码生成与内部流水线
- 相关文件和函数：`src/agents/code_generator/__init__.py` `generate` L163、`run_pipeline` L759、`_fallback_generate` L503、`godot_templates.match_component`。
- Prompt 文件：`config/prompts/code_generator_system.txt`，只在 `_generate_game_code` 使用。
- LLM 调用位置：`_generate_game_code` L449。其前有模板短路 L192–L206。
- 输入数据来源：当前任务、GDM、已生成代码前 500 字、`genre_match`、可选 `_memory_context`、可选向量库。记忆与向量库默认不提供内容（见基础设施报告）。
- 输出数据结构：`code_generated` 字典、`code_artifacts` 列表、`task_plan`、`review_result`、`final_review_result`。
- 输出是否经过校验：`validate_all` 的异常被 `except: pass`（L810–L811）。验证 warnings 只是字符串，不决定任务状态。
- 是否真正执行了职责：能产出 GDScript 文本。默认先走模板。非代码任务写 markdown 占位。`run_pipeline` 在 Phase 2 之前就把任务标 completed（L796–L797）。
- 是否影响下游决策：文件内容会被 Godot 阶段 `import_files`。审查结果不回写任务状态。
- 失败时是否正确处理：LLM 异常变成硬编码脚本并继续（L483–L485）。图节点只有 pipeline 抛异常才记 error（workflow L409–L410），兜底不抛。
- 真实性等级：L2
- 存在的问题：一条函数同时承担生成、审查编排和“假装完成”。审查类 Agent 没有自己的图节点，失败域也不隔离：pipeline 里审查抛异常会让整个代码节点失败，与“独立故障隔离”的文件头注释不符。
- 问题产生的原因：为消除空产物死循环而提前完成；模板优先是成本优化，但没有来源标记。
- 需要怎样修改：拆成“生成”与“验收”两段状态。生成来源写入 metadata。硬编码 `pass` 体不得进入 `code_generated` 的交付集合。
- 修改后的验收标准：三种来源（组件模板、LLM、硬编码兜底）在产物 metadata 中可区分；兜底来源的任务状态为 failed。
- 优先级：P0
- 启用：默认启用

## SceneGenerator

- 功能名称：场景生成
- 相关文件和函数：`src/agents/scene_generator/__init__.py` `execute` L30、`_generate_scene_description` L160、`_generate_via_llm_ir` L224、`_fallback_scene` L442。
- Prompt 文件：`config/prompts/scene_generator_system.txt`。`_generate_via_llm_ir` 使用的 system 内容是代码里的短句（L307），**没有调用** `get_prompt_template("scene_generator_system")`。该 Prompt 文件当前无生产读取点（全仓库仅文件自身）。
- LLM 调用位置：仅 Level 2 `_generate_via_llm_ir` L305。Level 1 `match_template(gdm)` 命中 `GENRE_SPECS` 时提前返回（L178–L190 与 `scene_templates.py` L168–L175）。
- 输入数据来源：requirements、task_plan、GDM、file_metadata。
- 输出数据结构：`scene_status`（built/skipped/error）、`scene_description`、`scene_ir`、`scene_path`。IR 经 `repair_scene_ir`。
- 输出是否经过校验：Pydantic 校验器把非法值改成默认值，不失败。写盘成功不加载场景。`compile_status` 恒为 `skipped`（L147）。
- 是否真正执行了职责：会生成结构化场景并在 `auto_build_scene` 时写出 `.tscn` 文本。默认配置不自动构建。已知品类不调用模型。
- 是否影响下游决策：描述 JSON 被 `_try_godot_pipeline_headless` 用来 `build_production_tscn`。任务完成态把 `skipped` 当成完成。
- 失败时是否正确处理：四级都失败才 error。模板异常被吃掉后继续下一级（L191–L192），最终仍可能返回一份平台跳跃场景。
- 真实性等级：L2
- 存在的问题：Prompt 文件是死的。LLM 场景设计在默认品类上不执行。脚本存根 `_generate_script_stub` 会在磁盘写另一套与 CodeGenerator 无关的脚本（L343–L393），且仅非沙箱分支调用（L134–L135）。
- 问题产生的原因：模板优先保证离线可跑；Prompt 与调用未接上。
- 需要怎样修改：`get_prompt_template` 真正传给 Level 2，或删掉未使用文件。场景任务的 completed 绑定引擎加载。存根脚本与代码任务写入同一字典，避免两套玩家脚本。
- 修改后的验收标准：关闭模板匹配的夹具下，请求体含 `scene_generator_system.txt` 的约束句；默认 platformer 夹具下 metadata 标明 `template` 且 LLM 客户端调用次数为 0。
- 优先级：P1
- 启用：默认启用

## CodeReviewer

- 功能名称：审查
- 相关文件和函数：`src/agents/code_reviewer/__init__.py` `review` L32、`_llm_review` L84。
- Prompt 文件：`config/prompts/reviewer_system.txt`，仅 `_llm_review`。
- LLM 调用位置：`llm.chat_json` L102，条件是 `review.llm_review` 为真。配置缺省为假。
- 输入数据来源：pipeline 传入的 `code_artifacts`，不是磁盘上 Godot 已编译的文件。
- 输出数据结构：`passed`、`score`、`issues`、`needs_refactor`、`blocking_issues`。`suggestions` 始终空列表。
- 输出是否经过校验：无。LLM 返回非 dict 或 `parse_error` 时当没有问题（L111–L115）。
- 是否真正执行了职责：默认只做三次子串检查（L50–L63）。不审查玩法是否实现。
- 是否影响下游决策：`needs_refactor` 调用 RefactorAgent，而 Refactor 默认不改代码。`passed=False` 会把 `blocking_issues` 交给 Debugger（`run_pipeline` L839–L848）。静态检查里高严重度列表通常是空的，因为缺 `extends` 的严重度是 `medium`，`blocking_issues` 只收集 `high`（review L80，pipeline L840）。medium 问题触发重构（空转）和 `passed=False`，但进入 Debugger 的是空的 blocking 列表；warnings 里的验证字符串仍可能触发修复。
- 失败时是否正确处理：LLM 审查异常被记日志后忽略，审查结果仍可能 `passed=True`。
- 真实性等级：L1
- 存在的问题：类注释写“独立故障隔离”，调用方在 pipeline 内直接 `await`，异常会冒泡到代码节点。
- 问题产生的原因：默认 fast_mode 来自缺失的配置段，不是来自显式的生产配置。
- 需要怎样修改：用解析器做默认审查；`passed` 进入任务状态；LLM 失败时 `passed` 不得保持真。
- 修改后的验收标准：`tests/unit/test_review_agents.py` 今天锁定了“TODO 即 issue”的行为，应追加一条：medium 问题导致任务状态 failed。现有测试通过不等于审查完成。
- 优先级：P0
- 启用：默认启用（静态）

## Refactor

- 功能名称：重构
- 相关文件和函数：`src/agents/refactor/__init__.py` `refactor` L30–L61。
- Prompt 文件：`config/prompts/refactor_system.txt` 存在。本类不调用 `get_prompt_template`。
- LLM 调用位置：无。
- 输入数据来源：审查结果与 artifacts。
- 输出数据结构：同结构列表。fast_mode 默认 True 时原样返回（L38–L39）。否则 metadata 多一个 `refactored: True`，内容相同（L54–L60）。
- 输出是否经过校验：无。
- 是否真正执行了职责：没有重写、没有提取函数、没有跑格式化。
- 是否影响下游决策：返回列表替换 pipeline 的 artifacts。内容不变，后续测试和修复看到的代码与重构前相同。
- 失败时是否正确处理：无失败分支。
- 真实性等级：L1
- 存在的问题：该 Agent 没有独立存在的必要。它不隔离故障，也不产生差异。
- 问题产生的原因：拆类时保留了钩子，规则留在注释“此处可扩展”。
- 需要怎样修改：删除 `RefactorAgent`、Prompt 和 `llm.models.refactor`，直到有一个能改变 `content` 并通过复检的实现。
- 修改后的验收标准：删除后默认流水线产物字节级不变（因为今天就不变）。若保留新实现，则必须有失败用例证明内容改变且 Godot 仍能解析。
- 优先级：P1
- 启用：默认启用且无操作

## TestGenerator

- 功能名称：测试生成
- 相关文件和函数：`src/agents/test_generator/__init__.py` `generate_tests` L31–L75。
- Prompt 文件：`config/prompts/test_generator_system.txt`。本类不读取它。`llm.models.test_generator` 无使用点。
- LLM 调用位置：无。
- 输入数据来源：`code_artifacts` 中 `.gd` 文本里的 `class_name` 正则。
- 输出数据结构：追加的测试 artifact。断言第二则是 `assert_true(true, "占位测试")`（L63）。
- 输出是否经过校验：不检查生成的测试自身能否被 Godot 解析。`preload` 路径把 `res://` 去掉后再加回（L57），对已是相对路径的文件可用，对 `res://` 前缀会变成 `res://res://` 的双前缀风险：`fpath.replace('res://', '')` 若 path 已含 `res://` 则只替换一次，模板又写了 `res://{...}`。若 `file_path` 已是 `res://scripts/a.gd`，结果是 `res://scripts/a.gd`，正确。若调用方传入已经替换过的路径则可能重复。当前 pipeline 使用生成器给出的路径，多数带 `res://`。
- 是否真正执行了职责：没有执行测试。
- 是否影响下游决策：测试文件进入 `code_generated`，可能被当成产品脚本写入工程并参与 `check_scripts`。占位测试若语法错误会制造额外编译失败；若被拷进工程，也不是游戏逻辑。
- 失败时是否正确处理：无。
- 真实性等级：L1
- 存在的问题：独立 Agent 与 Prompt/模型配置均未参与行为。测试文件污染交付物。
- 问题产生的原因：从 `_generate_tests` 原样搬出。
- 需要怎样修改：默认 `test.enabled: false`，直到 GUT 进程真正运行。运行失败写入 `test_report`。
- 修改后的验收标准：默认工程产物中不出现 `assert_true(true`。开启后至少一条断言失败能使任务 failed。
- 优先级：P1
- 启用：默认启用

## Debugger

- 功能名称：调试修复
- 相关文件和函数：`src/agents/debugger/__init__.py` `submit_feedback` L42、`_fix_fallback` L159。
- Prompt 文件：调用的是 `code_generator_system`（L80），不是独立的 `config/prompts/debugger_system.txt`。后者存在但本类未读取。修复提示因此带着“生成代码”的系统约束，而不是调试专用约束。
- LLM 调用位置：`self.llm.chat` L112。
- 输入数据来源：调用方传入的 `error_log` 字符串，加上 `code_generated` 里全部 `.gd` 全文（L71–L74），需求与 GDM 的 genre/core_loop。
- 输出数据结构：`code_generated`、`fix_history`、`fix_attempts`。
- 输出是否经过校验：只要求 `parse_code_response` 非空。不重新解析 GDScript，不跑引擎。
- 是否真正执行了职责：会请求模型替换文件内容。这是分析+改写，不是已验证的修复。
- 是否影响下游决策：冒烟路径会把新内容 `import_files` 后再跑场景。pipeline 路径只把新内容放进 state。`fix_history.success` 在复检前为 True 会让 `_phase_metrics` 的 `record_fix_attempt(True)`（workflow L2011–L2012）记一次成功修复。
- 失败时是否正确处理：兜底 `success: False` 且不改文件，这一点是对的。模型返回了错误的“修复”会被记成成功，这一点是错的。
- 真实性等级：L2
- 存在的问题：使用错误的 Prompt 文件。成功位过早。
- 问题产生的原因：从代码生成修复函数拆出时沿用了生成器的系统提示。
- 需要怎样修改：读取 `debugger_system.txt`。`success` 改由复检写入。
- 修改后的验收标准：日志或测试断言系统消息来自 `debugger_system.txt`；复检仍失败时指标 `record_fix_attempt` 收到 False。
- 优先级：P0
- 启用：默认启用（有错误时）

## MainReviewer

- 功能名称：主审查 / 最终门禁
- 相关文件和函数：`src/agents/main_reviewer/__init__.py` `final_check` L32、`_llm_final_review` L75。
- Prompt 文件：`config/prompts/main_reviewer_system.txt`，仅可选 LLM 分支。
- LLM 调用位置：`chat_json` L97，需 `final_check.llm_review`。缺省关闭。
- 输入数据来源：本任务 artifacts、`game_design_model`、`scene_description`。场景任务通常排在代码任务之后，审查代码任务时 `scene_description` 往往还是空的，于是“场景没有实体”会变成 warning（L53–L55），但此时场景还没生成。
- 输出数据结构：`passed`、`warnings`、`llm_review`。
- 输出是否经过校验：无。
- 是否真正执行了职责：字段空值检查是真的。它不读 Godot 输出，也不否决流程。
- 是否影响下游决策：不影响任务状态、不影响路由、不影响 API `success`。
- 失败时是否正确处理：LLM 异常变 `{}`，`passed` 仍只看 warnings。
- 真实性等级：L1
- 存在的问题：与 CodeReviewer 的 TODO 扫描重复。独立类没有增加决策。
- 问题产生的原因：拆分时复制了检查清单，忘记接门禁。
- 需要怎样修改：与 CodeReviewer 合并成一次检查，或让本类成为唯一能把 `is_complete` 置假的地方，并在场景任务完成后再跑。
- 修改后的验收标准：缺 `win_conditions` 时工作流结束状态含 failed 任务。场景尚未生成时不得因为空 `scene_description` 失败（避免时序误报），场景任务之后再查实体。
- 优先级：P0
- 启用：默认启用（不拦截）

## Reflector

- 功能名称：反思
- 相关文件和函数：无 Python 类。`config/config.yaml` L102–L106 保留模型名。`docs/DESIGN_INTENT.md` 记载 `src/agents/reflector/__init__.py` 已删除。
- Prompt 文件：无 `reflector_system.txt`。
- LLM 调用位置：无。
- 输入数据来源：无。
- 输出数据结构：无。
- 输出是否经过校验：无。
- 是否真正执行了职责：否。
- 是否影响下游决策：否。
- 失败时是否正确处理：不适用。
- 真实性等级：L0
- 存在的问题：配置会让运维以为还有一个模型槽位在消耗路由或配额设计。
- 问题产生的原因：删除源码时未删配置。
- 需要怎样修改：删除配置项。不要为了“十一个 Agent”补一个空类。
- 修改后的验收标准：配置与 `src/agents` 均无 reflector。
- 优先级：P2
- 启用：已废弃

## 点名之外、容易被当成 Agent 的代码

这些不在本次十个名字里，但会影响“有多少智能体在工作”的判断：

- `UIGeneratorAgent.execute` 不使用构造参数 `llm_client`（`ui_generator/__init__.py` L127–L128）。UI 来自 GDM 的确定性节点拼装，会写 `.tscn` 与脚本。这是 L2 的生成器，不是 LLM Agent。未知动作会写成带 `TODO` 和 `pass` 的脚本（约 L599–L675）。
- `AudioGeneratorAgent` 同样声明不使用 LLM 客户端做需求理解（`audio_generator/__init__.py` L102–L103）。它会调用 TTS/音频模型写字节（L374 附近）。`src/models/audio_model.py` 对 OpenAI TTS、Edge、ElevenLabs、Suno 等分支 `raise NotImplementedError`。未配置可用 provider 时，任务会失败或走本地程序化音频（需结合 `audio_engine` 的 fallback）。音频不是默认每个 GDM 都有任务：Planner 只在 GDM 含 dialogues/sfx/bgm 等字段时追加（`planner/__init__.py` L280–L296）。
- `RequirementAnalyzer` 才是主图第一个节点，却不在 `/api/v1/agents` 的宣传与用户点名列表对齐检查里。列表在 `src/api/main.py` L749–L765，其中没有 Reviewer、Refactor、Test、Debugger、MainReviewer。公开列表比内部类更短，两边都不等于真实行为。
