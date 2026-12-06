# 整改路线图

审计日期：2026-12-02  
性质：只列出修改方向、原因、验收标准和优先级。本次不改业务源码、不删模块、不重构。  
顺序原则：先让“成功”与引擎事实一致，再删或合并没有行为的类型，最后才添加新的模型调用。在 P0 完成前，不要新增 Agent。

总等级提醒：默认用户路径不是 L3。对外材料在 P0 关闭前应写成“可生成 Godot 草稿”，不要写成“自动审查、重构、测试、修复并验收可玩”。

## P0 — 成功语义与引擎事实

### P0-1 业务成功与 HTTP 成功分离

- 功能名称：生成接口成功位
- 相关文件和函数：`src/api/main.py` `generate_code_sync`；`workflow._phase_finalize`；`workflow._run_recipe` 的 complete 事件
- 实际调用链：工作流返回后直接 `success=True`；配方事件写死 `runnable: True`
- 当前真实实现情况：传输成功覆盖业务失败
- 真实性等级：L1
- 存在的问题：调用方无法从布尔值知道游戏是否跑过
- 问题产生的原因：单布尔响应
- 需要怎样修改：
  1. 同步与流式完成事件增加 `business_ok`。
  2. `business_ok` 为真的充要条件：`scenes/main.tscn` 存在；`check_scripts` 退出码 0 且 stdout 含本次脚本的 `GFCHECK_OK`；冒烟 `runnable is True` 且 `skip_reason` 为空。
  3. 配方命中走同一判定，删除常量 `runnable: True`。
  4. `ctx.success` / `record_workflow_run` 使用 `business_ok`，不要只用“图没抛异常”。
- 修改后的验收标准：三份夹具（无引擎、Parse Error、冒烟 stderr 含 `SCRIPT ERROR`）全部 `business_ok=false`。一份已知能跑 30 帧的最小工程 `business_ok=true`。
- 优先级：P0

### P0-2 冒烟跳过不得为通过，不得烘焙配方

- 功能名称：运行时冒烟
- 相关文件和函数：`GodotRuntimeSmoke.run_scene`；`_runtime_smoke_test`；`_bake_if_verified`
- 实际调用链：缺二进制 → `runnable=True` → 烘焙
- 当前真实实现情况：跳过与通过同值
- 真实性等级：L1
- 存在的问题：假配方会在下次请求跳过 LLM 并再次宣称可玩
- 问题产生的原因：`skip_when_unavailable` 默认真，并映射到通过
- 需要怎样修改：跳过时 `runnable=None`、`skipped=True`。烘焙条件改为 `runnable is True and not skip_reason`。已存在的、由跳过逻辑写出的配方在加载时若无配套 `runtime_smoke.json` 且 `runnable` 证据，视为无效，不走快速路径。
- 修改后的验收标准：无引擎跑一次生成，`data` 或项目下的配方条数不增加；`state.runnable` 为 null。
- 优先级：P0

### P0-3 语法检查必须真的检查到脚本

- 功能名称：headless 校验
- 相关文件和函数：`GodotEditor.check_scripts`；`addons/gameforge/syntax_check.gd`
- 实际调用链：`godot --script res://addons/gameforge/syntax_check.gd`，主路径不拷贝该文件
- 当前真实实现情况：成功=错误正则为空，且忽略退出码
- 真实性等级：L1（成功位）
- 存在的问题：检查器缺失时可能报编译成功
- 问题产生的原因：拷贝逻辑只做在截图函数
- 需要怎样修改：与 `render_screenshot_frame` 一样，运行前把 `syntax_check.gd` 拷入工程。退出码非 0、或没有任何 `GFCHECK_OK`/`GFCHECK_FAIL` 行、或存在 `GFCHECK_FAIL`，均为失败。`_phase_godot` 在失败时调用已写好的 `_godot_compile_loop_headless`，或把那份死代码删掉二选一。不要两套行为并存还不说明哪套在跑。
- 修改后的验收标准：临时工程初始无 addon 目录，检查结束后目录内有检查脚本，故意的语法错误使 `compile_result.status=error`。修复环若保留，则同一错误在下一轮输出中消失后才允许 success。
- 优先级：P0

### P0-4 任务完成与门禁

- 功能名称：completed / final_check / 审查
- 相关文件和函数：`CodeGeneratorAgent.run_pipeline`；`MainReviewerAgent.final_check`；`OrchestratorAgent.get_next_task`；`_run_scene_task`
- 实际调用链：生成函数先把任务标完成，门禁结果不读
- 当前真实实现情况：skipped、占位文档、审查失败都可以变成进度 100%，队列里没有 pending 就 `is_complete`
- 真实性等级：L1
- 存在的问题：编排器把失败当成做完
- 问题产生的原因：死循环修复时选择了提前完成
- 需要怎样修改：
  1. 状态增加 `skipped`。文档占位、空 UI、关闭的自动构建使用 skipped，且 skipped 不满足依赖。
  2. `completed` 只在 P0-1 的检查通过后写入。
  3. 存在 `failed` 时禁止 `is_complete=True`。
  4. `final_check.passed=False` 把该任务标 failed。
  5. 场景尚未生成时，主审查不要因为空场景描述失败；把场景一致性检查挪到场景任务之后。
- 修改后的验收标准：只有文档任务和一份 `pass` 脚本的计划，结束时 `is_complete=false`，`business_ok=false`，文档任务为 skipped。
- 优先级：P0

### P0-5 修复成功位后置

- 功能名称：Debugger 历史
- 相关文件和函数：`DebuggerAgent.submit_feedback`；各调用方复检处；`_phase_metrics`
- 实际调用链：解析成功即 `success=True`，指标立刻当修复成功
- 当前真实实现情况：复检不回写该字段
- 真实性等级：L1（标志）/ L2（文本替换）
- 存在的问题：监控里的修复率不可信
- 问题产生的原因：标志写在错误的层
- 需要怎样修改：`submit_feedback` 只返回补丁与 `applied=true/false`。`success` 由 guard/compile/smoke/playtest 的第二次执行写入。Debugger 改读 `debugger_system.txt`。
- 修改后的验收标准：补丁后引擎错误仍在，`record_fix_attempt` 的参数为 false；错误消失时为 true。
- 优先级：P0

### P0-6 默认评测停止使用假编译分

- 功能名称：`run_evaluation`
- 相关文件和函数：`src/eval/metrics/__init__.py` `compile_success_rate`、`.cs` 分支、`fix_efficiency`；`workflow._post_process`
- 实际调用链：每次生成都算分并可能写入 `data/eval_reports`
- 当前真实实现情况：括号匹配；质量分不看 `.gd`；无修复=100；无 gd=100
- 真实性等级：L1
- 存在的问题：报告可以被当成质量证明
- 问题产生的原因：指标从 C# 时期留下来，无数据被定义成满分
- 需要怎样修改：编译分只引用 P0-3 的结果。质量与命名扫描 `.gd`。无数据标记 skipped，不进 `overall_score`。`evaluate_run` 从 `_playtest` 里挪到验证阶段，playtest 关闭时试玩项 skipped，完整性与冒烟项仍计算。
- 修改后的验收标准：一份括号平衡但 Godot 报 Parse Error 的脚本，`compile_success.value==0`。无 `.gd` 的 state 不产生 100 分编译项。
- 优先级：P0

## P1 — 没有行为的模块：合并或删除

以下建议在 P0 之后执行。删除前先改文档与配置，避免再次留下“配置还在、类已没”的 Reflector 式残留。

### P1-1 删除 RefactorAgent，直到它能产生 diff

- 功能名称：重构
- 相关文件和函数：`src/agents/refactor/__init__.py`；`config/prompts/refactor_system.txt`；`llm.models.refactor`
- 实际调用链：pipeline 在 `needs_refactor` 时调用，默认原样返回
- 当前真实实现情况：空操作
- 真实性等级：L1
- 存在的问题：多一个类、一份模型配置、一份 Prompt，输出与输入相同
- 问题产生的原因：拆类保留钩子
- 需要怎样修改：从 `run_pipeline` 去掉调用。删除类、Prompt、模型配置。以后若要重构，验收是 content diff 且 Godot 复检通过。
- 修改后的验收标准：默认生成的 `code_generated` 与删除前字节相同（今天重构就不改字节）。代码库中无 `RefactorAgent`。
- 优先级：P1

### P1-2 测试生成默认关闭

- 功能名称：GUT 桩
- 相关文件和函数：`TestGeneratorAgent.generate_tests`；`config/prompts/test_generator_system.txt`（未使用）；`llm.models.test_generator`（未使用）
- 实际调用链：默认往 `code_generated` 追加 `assert_true(true)` 文件，可能被写进 Godot 工程
- 当前真实实现情况：不运行测试
- 真实性等级：L1
- 存在的问题：占位测试污染工程，还让“已生成测试”看起来像做过验证
- 问题产生的原因：生成与执行被拆开后执行端没接
- 需要怎样修改：默认 `agents.test_generator.test.enabled: false`。删除未使用的模型槽位，或让生成真正调用该模型和 Prompt。执行器落地前，不要把测试文件放进交付工程。
- 修改后的验收标准：默认 `projects/<id>` 下无 `*_test.gd`。开启执行器后，失败断言使 `test_report.failed>=1` 且 `business_ok=false`。
- 优先级：P1

### P1-3 审查降级为静态检查器，或接上解析器

- 功能名称：CodeReviewer 与 MainReviewer
- 相关文件和函数：两者的 `review` / `final_check`
- 实际调用链：pipeline 内顺序调用，结论不拦截（P0-4 会接门禁）
- 当前真实实现情况：子串与字段空值；LLM 默认关
- 真实性等级：L1
- 存在的问题：两个类重复 TODO 扫描；主审查在场景生成前看场景
- 问题产生的原因：按角色拆文件，没有按决策拆
- 需要怎样修改：合并成一个 `StaticGate`，规则是 P0 的引擎结果加 GDM 字段。LLM 审查保留为可选函数，失败时不得把问题列表当成空。不需要两个 Agent 类才能完成这件事。
- 修改后的验收标准：只剩一个门禁入口；TODO 与 Parse Error 都能把任务打成 failed。
- 优先级：P1

### P1-4 消息总线：接入或删除

- 功能名称：Message Bus
- 相关文件和函数：`src/core/state/bus.py`；`debug_feature`；UI/音频返回的 `message_bus`
- 实际调用链：无订阅者
- 当前真实实现情况：列表能拼接；调试端点能自问自答
- 真实性等级：L1
- 存在的问题：字段形状不一致，增加状态复杂度
- 问题产生的原因：先做了运输层
- 需要怎样修改：删除 `message_bus`、reducer、调试 feature 和 UI/音频里的假消息。若产品确实要 Agent 互发消息，第一条消息必须改变任务图，并有测试证明没有这条消息时任务图不同。在那之前不要保留“已支持协作总线”的描述。
- 修改后的验收标准：`rg messages_for src` 只有实现或为零；生成 state 无该键。
- 优先级：P1

### P1-5 Orchestrator 与 Planner 的模型配置

- 功能名称：编排/规划的 LLM 槽位
- 相关文件和函数：`OrchestratorAgent`（Prompt 不发送）；`PlannerAgent.plan`（有 GDM 则不调用 LLM）
- 实际调用链：规则函数
- 当前真实实现情况：调度与投影是真的，模型不是
- 真实性等级：规则 L2；“LLM Agent” 宣称 L0
- 存在的问题：配置和 Prompt 描述了另一条不存在的系统
- 问题产生的原因：短路写在调用之前，Prompt 当文档留在代码里
- 需要怎样修改：二选一。保留规则实现并删除 `llm.models.orchestrator`、未使用 Prompt、Planner 的死分支；或者让无可信 GDM（`gdm_source=keyword_fallback`）时强制 LLM 规划，并让编排只输出白名单 JSON。不要维持“配置了模型但永远不调用”的第三态。Orchestrator 作为独立类可以留下，它现在就是一个函数，没有第二套策略，不必再包 LLM。
- 修改后的验收标准：文档中的调用次数与测试里的 `chat` 计数一致。
- 优先级：P1

### P1-6 场景 LLM 与 Prompt 对齐

- 功能名称：SceneGenerator Level 2
- 相关文件和函数：`_generate_via_llm_ir`；`scene_generator_system.txt`；`match_template`
- 实际调用链：已知品类直接模板
- 当前真实实现情况：模板 IR → tscn 文本是真的；Prompt 文件未被读取
- 真实性等级：模板 L2；Prompt L0
- 存在的问题：文件与调用不一致，品类一命中就看不到模型场景
- 问题产生的原因：模板优先没有来源字段
- 需要怎样修改：metadata `scene_source=template|llm|default_ir|hardcoded`。要么把 `scene_generator_system.txt` 传进 Level 2，要么删除该文件。非法 IR 枚举改为校验失败，不要改成 `decoration` 再当成功。
- 修改后的验收标准：platformer GDM 的 `scene_source=template` 且场景模型调用次数为 0；故意损坏的 role 使场景任务 failed，而不是变成装饰物。
- 优先级：P1

### P1-7 MCP 占位工具

- 功能名称：引擎 MCP 的 build_scene 与 smoke
- 相关文件和函数：`src/mcp/servers/engine_server.py` L199–L230
- 实际调用链：工具名已注册
- 当前真实实现情况：返回 success 占位字符串
- 真实性等级：L1
- 存在的问题：启用中的 MCP 会谎报场景已建、冒烟已过
- 问题产生的原因：注释中的 for now 进了默认配置
- 需要怎样修改：改为调用 `build_production_tscn` 与 `GodotRuntimeSmoke.run_scene`，或返回错误码并不要 `status=success`
- 修改后的验收标准：调用 smoke 工具且无引擎时结果不是 success；有引擎时 stderr 被带回
- 优先级：P1

### P1-8 记忆不要假装影响生成

- 功能名称：ProjectMemory
- 相关文件和函数：`get_context_for_agent`（无调用）；`_phase_memory`；`_post_process` 里的 `solution="自动修复或跳过"`
- 实际调用链：只保存 JSON
- 当前真实实现情况：不进入提示词
- 真实性等级：L1
- 存在的问题：解决方案是常量
- 问题产生的原因：load 与注入是两个未接上的函数
- 需要怎样修改：删除未调用的上下文函数，或在 `_generate_game_code` 前把 `to_prompt_context()` 写入 `_memory_context`，并断言提示词含上一次真实错误而不是常量“自动修复或跳过”。增量生成里把 `get_relevant_context(project_name)` 当成 GDM 存储的用法是错的（返回的键是 decisions/patterns/errors/learnings，没有 `game_design_model`），应单独修或关掉默认增量（增量本来就是 `enabled` 缺省 False）。
- 修改后的验收标准：第二次生成的代码提示词包含第一次引擎错误摘录；或代码路径不再声称有记忆上下文。
- 优先级：P1

### P1-9 来源标记（模板 vs 模型 vs 兜底）

- 功能名称：生成来源
- 相关文件和函数：GameDesigner、CodeGenerator、SceneGenerator 的兜底与模板分支
- 实际调用链：所有分支返回同一种“完成”结构
- 当前真实实现情况：调用方分不清
- 真实性等级：内容往往 L2，标签 L1
- 存在的问题：关键词平台游戏与模型设计的项目在 API 里一样
- 问题产生的原因：兜底为了流程不断
- 需要怎样修改：每个 GDM、每个文件、每个场景带 `source`。`keyword_fallback` 与 `hardcoded_pass` 强制 `business_ok=false`。
- 修改后的验收标准：断网夹具的每个 `.gd` metadata 都不是 `llm`。
- 优先级：P1

## P2 — 清理残留与文档

### P2-1 Reflector 配置

- 功能名称：已删除的反思模型槽
- 相关文件和函数：`config.yaml` `llm.models.reflector`
- 实际调用链：无
- 当前真实实现情况：L0
- 存在的问题：配置漂移
- 问题产生的原因：删文件未删配置
- 需要怎样修改：删除该段。不要补空类。
- 修改后的验收标准：仓库无 reflector 模型键、无 Reflector 类。
- 优先级：P2

### P2-2 死 Prompt 与死写盘入口

- 功能名称：未读取的 Prompt；`write_project` 未进主链
- 相关文件和函数：`debugger_system.txt`（Debugger 未读）、`scene_generator_system.txt`（未读）、`orchestrator_system.txt`（不发送）、`scene_to_godot.write_project`
- 实际调用链：见各审计报告
- 当前真实实现情况：文件在，调用不在
- 真实性等级：L0
- 存在的问题：后续维护者会按文件名修错地方
- 问题产生的原因：多次拆分
- 需要怎样修改：P0-5 / P1-5 / P1-6 决定保留的 Prompt 必须有读取点；其余删除。`write_project` 若继续只为测试和预览服务，在模块文档字符串标明“非工作流主路径”。主路径保持 `build_production_tscn`。
- 修改后的验收标准：每个 `config/prompts/*.txt` 都有生产读取点，或文件不存在。
- 优先级：P2

### P2-3 README / CLAUDE.md 的引擎客户端

- 功能名称：GodotHttpClient、GodotWsClient
- 相关文件和函数：仓库文档仍列文件名；`src/engine/godot/` 已无这两个模块
- 实际调用链：无
- 当前真实实现情况：已删除
- 真实性等级：文档 L0
- 存在的问题：安装插件走 8765 的说明会让用户做无用步骤
- 问题产生的原因：代码删除后架构总览未改（本次审计不改这些文档，只记录）
- 需要怎样修改：架构图改为 headless 子进程。插件只保留仍被拷贝的 `syntax_check.gd`、预览、试玩记录器。
- 修改后的验收标准：`rg godot_http_client` 在 README 与 CLAUDE.md 中无有效安装步骤。
- 优先级：P2

### P2-4 向量库与图片/音频

- 功能名称：RAG、AI 贴图、TTS
- 相关文件和函数：`vector_store.search_similar_code`；`asset_forge`；`audio_model` 的 `NotImplementedError` 分支
- 实际调用链：Qdrant 不在则空检索；无 key 则程序化图或音频失败
- 当前真实实现情况：可选 L2，失败分支应诚实
- 真实性等级：可选
- 存在的问题：容易被写成默认艺术与默认配音
- 问题产生的原因：能力与开关分散
- 需要怎样修改：默认说明写“无 Qdrant / 无图像 key / 无 TTS key 时的实际产物”。未实现的 provider 保持抛错，不要改成返回静音并 success。
- 修改后的验收标准：未实现 provider 的单测期望异常；程序化贴图的 metadata.provider 不是线上图像模型名。
- 优先级：P2

## 建议的落地顺序

1. P0-2、P0-3、P0-5：让引擎结果写进 state（否则后面的布尔没有数据源）。  
2. P0-1、P0-4：API 与任务状态改读这些结果。  
3. P0-6：评测改读同一结果，避免两套分数。  
4. P1-1 至 P1-4：删掉空转模块，减少下一轮审计的表面积。  
5. P1-5 至 P1-9：把模板、模型和兜底标清楚。  
6. P2：配置与文档对齐。

## 验收时不要再用的信号

- 类存在、Prompt 文件存在、`config.yaml` 有模型名  
- `current_phase` 字符串  
- 任务 `status=completed` 的比例  
- `run_evaluation` 的 overall_score  
- 无 Godot 的集成测试全绿  
- `fix_history.success` 在复检之前的值  
- MCP 工具返回的 `status=success` 且 message 含 placeholder  

## 验收时必须看到的信号

- Godot 进程的退出码、stdout 中的 `GFCHECK_*`、stderr 中的运行时错误  
- 修复前后同一条错误签名的出现与消失  
- 每个交付文件的 `source` 字段  
- `business_ok` 与上述引擎信号一致  
- 被宣称删除或未实现的符号，在 `src/` 中确实没有生产调用方  
