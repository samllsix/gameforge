# Mock、Stub 与伪实现报告

审计日期：2026-12-02  
方法：全局检索 `TODO`、`FIXME`、`NotImplementedError`、`Mock`、`Stub`、`Fake`、`placeholder`、`fallback`、`dummy`、`return True`、`pass`，再按调用关系剔除测试夹具、合法的异常吞掉（清理临时文件）和 GDScript 语法里的 `pass`。下面只保留会改变生产行为或成功语义的命中。

判定用语：

- 测试专用：生产默认路径到不了。
- 降级：主路径失败后的替身，会冒充正常结果。
- 伪成功：返回成功/通过/可运行，但对应动作没发生。
- 空操作：函数被调用，状态除日志或标记外不变。

## 1. 允许存在的测试替身（不是生产缺陷）

| 位置 | 用途 | 判定 |
| --- | --- | --- |
| `src/adapters/mock_client.py` `LocalMockClient` | `create_client("mock")` | 仅测试/显式后端。Agent 默认 `get_llm_client` 不走这里 |
| `src/utils/llm_client.py` `StubLLMClient` | `GAMEFORGE_LLM_STUB=1` 或 `llm.stub.enabled` | 立即抛 `LLMStubUnavailable`，迫使 Agent 走各自兜底。配置文件里该开关是注释（`config.yaml` L215–L219），默认关 |
| `tests/**` 里的 `monkeypatch` / `MagicMock` | 单测 | 见测试报告。生产不导入这些测试 |

Stub 的危险不在类本身，而在各 Agent 捕获异常后仍返回与成功相同的结构。Stub 只是把这个路径变成离线可复现。线上 401、超时、空响应也会进同一兜底。

## 2. 伪成功（P0）

### 2.1 同步生成接口

- 功能名称：`GenerateResponse.success`
- 相关文件和函数：`src/api/main.py` `generate_code_sync` L583–L588；异步提交 `generate_code` L511–L515 的 `success=True` 只表示任务入队，语义还算诚实
- 实际调用链：`workflow.run` 返回 dict 后直接构造响应，不读 `runnable`、`error_log`、`final_review_result`
- 当前真实实现情况：协程未抛异常即为成功
- 真实性等级：L1
- 存在的问题：业务失败与传输成功共用一个布尔
- 问题产生的原因：响应模型只有一个 success
- 需要怎样修改：入队接口改名为 `accepted`。同步接口的成功绑定引擎复检
- 修改后的验收标准：冒烟 `runnable=False` 时 HTTP 体中业务成功为 false
- 优先级：P0
- 启用：默认

### 2.2 冒烟跳过记为可运行

- 功能名称：`GodotRuntimeSmoke.run_scene` 缺引擎分支
- 相关文件和函数：`src/engine/godot/runtime_smoke.py` L192–L200。注释原文是把降级当成通过
- 实际调用链：`_runtime_smoke_test` 看到 `result.runnable` 为真就返回成功（workflow L1046–L1051），并在 L1794 烘焙配方
- 当前真实实现情况：不启动进程，`exit_code=0`，`runnable=True`，错误列表里 pattern 为 `SKIPPED`
- 真实性等级：L1
- 存在的问题：跳过与通过无法被烘焙逻辑区分，因为烘焙只判断 `is True`
- 问题产生的原因：`skip_when_unavailable` 默认 True，为了 CI 不红
- 需要怎样修改：`runnable=None`，调用方禁止烘焙、禁止 API 成功
- 修改后的验收标准：不存在的 `editor_path` 下配方目录无新文件，`runnable` 为 null
- 优先级：P0
- 启用：默认

### 2.3 配方完成事件写死可运行

- 功能名称：配方快速路径收尾
- 相关文件和函数：`workflow._run_recipe` L1743–L1750
- 实际调用链：命中配方 → `_post_process` → 可能 `_try_godot_pipeline` → `ctx.stop=True` 跳过 `_phase_verify`
- 当前真实实现情况：事件字段 `runnable: True`、`scene_status` 默认 `"success"`
- 真实性等级：L1
- 存在的问题：未跑验证链却宣告可玩
- 问题产生的原因：快速路径复制完成事件时填了常量
- 需要怎样修改：复用 `_run_verification_chain` 的返回值填事件
- 修改后的验收标准：配方命中且引擎缺失时事件 `runnable` 不是 true
- 优先级：P0
- 启用：默认（`recipes.enabled` 缺省 True，workflow L106）

### 2.4 语法检查把“没查到错误行”当成编译成功

- 功能名称：`GodotEditor.check_scripts`
- 相关文件和函数：`src/engine/godot/__init__.py` L186–L260，解析器 `_parse_headless_errors` L286–L314
- 实际调用链：主 Godot 阶段 L1409–L1421 只看 `result.errors`
- 当前真实实现情况：不复制 `syntax_check.gd`，不读 `returncode`，不要求 stdout 出现 `GFCHECK_OK`
- 真实性等级：L1（成功位）/ 子进程本身是真调用
- 存在的问题：检查器没跑起来时仍可能 `success`
- 问题产生的原因：成功定义为“正则没匹配到 SCRIPT ERROR”
- 需要怎样修改：拷贝脚本；退出码非 0 或缺少 `GFCHECK_` 行即失败
- 修改后的验收标准：目标工程没有 `syntax_check.gd` 且未拷贝时，结果为 error
- 优先级：P0
- 启用：有引擎路径时

### 2.5 Debugger 的 success

- 功能名称：修复历史成功位
- 相关文件和函数：`DebuggerAgent.submit_feedback` L141–L147
- 实际调用链：解析出代码块即 `success: True`。指标 `_phase_metrics` 按该位计数
- 当前真实实现情况：尚未复检
- 真实性等级：L1（成功位）/ 改写动作 L2
- 存在的问题：失败的补丁被记成修复成功
- 问题产生的原因：记录写在调用方复检之前，且调用方不回写该位
- 需要怎样修改：复检函数覆盖 `success`
- 修改后的验收标准：补丁后错误文本仍在时历史记录为 false
- 优先级：P0
- 启用：有错误日志时

### 2.6 MCP 引擎占位工具

- 功能名称：`engine_server._build_scene`、`_run_smoke_test`
- 相关文件和函数：`src/mcp/servers/engine_server.py` L199–L230
- 实际调用链：MCP `tools/call` → 上述方法。注释写 “For now, return a placeholder”
- 当前真实实现情况：场景工具不调用 `scene_builder`。冒烟工具在 `validate()` 通过后不调用 `GodotRuntimeSmoke`，直接 `status: success`
- 真实性等级：L1
- 存在的问题：生产 MCP 配置 `mcp.enabled: true`（config.yaml L137–L138）。若客户端调用这两个工具名，会得到成功
- 问题产生的原因：工具表先注册，实现未替换
- 需要怎样修改：返回 `not_implemented`，或改为调用 `build_production_tscn` 与 `run_scene`
- 修改后的验收标准：占位路径的集成测试期望非 success；真实冒烟路径能在临时工程看到进程输出
- 优先级：P1
- 启用：MCP 默认开；这两个工具是假实现

同文件 `_compile_headless` 与 `_capture_screenshot` 会调用真实 `GodotEditor` 方法，不要把整个 engine server 判成假的。

### 2.7 评测满分缺省

- 功能名称：`compile_success` / `fix_efficiency` / 任务完成率
- 相关文件和函数：`src/eval/metrics/__init__.py` L97–L98（无 gd 文件值 100）、L263–L264（无修复历史值 100）、L244–L245（completed 计数）
- 实际调用链：每次 `_post_process` 都 `run_evaluation`
- 当前真实实现情况：分数来自字符串启发式和任务状态，不来自引擎
- 真实性等级：L1
- 存在的问题：空修复历史比“尝试过但失败”分数更高。占位文档任务抬高完成率
- 问题产生的原因：把“没有数据”编码成满分
- 需要怎样修改：无数据用 `skipped`，不进平均分。完成率分母排除占位任务，或占位任务不算 completed
- 修改后的验收标准：只有 markdown 占位和零次修复的 state，编译分与修复分均为 skipped 或 0，而不是 100
- 优先级：P0
- 启用：默认

### 2.8 任务完成位

- 功能名称：提前 completed
- 相关文件和函数：`CodeGeneratorAgent.run_pipeline` L776–L797；`_run_scene_task` L436–L441；`_run_specialist_task` L496–L498（无 error_log 即完成，含“GDM 没有 UI 所以空产出”）
- 实际调用链：Orchestrator 用 completed 判断依赖
- 当前真实实现情况：完成表示“这个函数返回了”，不表示验收
- 真实性等级：L1
- 存在的问题：文档任务、空 UI、跳过的场景都会让进度变成 100%
- 问题产生的原因：避免 pending 死循环的补丁
- 需要怎样修改：增加 `skipped` 状态并禁止它满足依赖；`completed` 只由验收写入
- 修改后的验收标准：文档占位任务状态为 skipped，依赖它的任务不会因此就绪；进度接口的 completed 计数不含 skipped
- 优先级：P0
- 启用：默认

## 3. 降级与硬编码（主路径会走到，结果是替身内容）

| 名称 | 位置 | 行为 | 等级 | 优先级 |
| --- | --- | --- | --- | --- |
| 需求关键词 spec | `requirement_analyzer._fallback_spec` L146 | LLM 失败后固定动作 `move/jump` | L1 替身 | P1 |
| 设计关键词 GDM | `game_designer._fallback_gdm` L274 | 默认 platformer，仍 `design_complete` | L1 替身 | P1 |
| GDM 合成模块 | `game_designer._normalize_gdm` L205 | 无 code_modules 时制造标准模块名 | 会改变下游任务，需标记来源 | P1 |
| 组件模板 | `code_generator._try_component_template` | `template_first` 默认真，跳过 LLM | L2 模板，不得称模型生成 | P2 |
| 场景品类模板 | `scene_templates.match_template` L168 | 已知 genre 跳过场景 LLM | L2 模板 | P1 |
| 场景 IR 兜底 | `scene_generator` L202–L217 `default_scene_ir` | LLM/模板异常后的品类蓝图 | 降级 | P1 |
| 硬编码场景 | `_fallback_scene` / `_platformer_scene` L442 | 无 IR 的最后手段 | L1 | P2 |
| 硬编码 GDScript | `_fallback_generate` 与 `_generate_*_godot` | LLM 失败仍交付玩家/敌人脚本 | L1 若被标完成 | P0 |
| 通用 `pass` 脚本 | `_generate_godot_generic` L741 | 空 `_ready`/`_process` | L1 | P0 |
| 脚本存根 | `scene_generator._generate_script_stub` L396 | 另一套玩家/敌人/拾取脚本 | 可能与代码任务冲突 | P1 |
| 代码整机模板 | `planner.match_template` + `_try_template_code` | 仅无 GDM 时；默认有 GDM 所以这条很少走到 | 死分支风险 | P2 |
| 美术/图片程序化回退 | `art_director._fallback_plan`、`ai_image_client` procedural fallback | 无 key 时色块或程序图 | 可选能力，必须在元数据标明 provider | P2 |
| 音频程序化 | `audio_engine._fallback_procedural` | TTS 失败时本地波形 | 可接受的降级，若对外称 TTS 则不可 | P2 |

这些降级里，只有“失败后仍使用成功阶段名 / completed”的才算伪实现。模板本身可以是正当的确定性实现，条件是产品说明与 metadata 写明 `source=template`。

## 4. 空操作与未接入

### 4.1 RefactorAgent

`refactor` 在 `fast_mode` 默认真时 return 输入（`refactor/__init__.py` L38–L39）。关闭后只改 metadata。Prompt 未读。判定：空操作，L1。建议删除直到有 diff。优先级 P1。

### 4.2 TestGenerator 恒真断言

`assert_true(true, "占位测试")`（test_generator L63）。不运行 GUT。判定：占位文本，L1。优先级 P1。

### 4.3 消息总线

`bus.publish` 无生产调用方。`messages_for` 只在非生产调试路由 `debug_feature`（api/main.py L769）。UI/音频写入的消息形状与 `publish()` 不一致。判定：未接入，L1。优先级 P1。

### 4.4 编排 Prompt

`orchestrator_prompt` 加载后不发送。判定：死资源，L0。优先级 P2。

### 4.5 场景 Prompt

`scene_generator_system.txt` 无 Python 读取点。Level 2 使用硬编码短 system（scene_generator L307）。判定：Prompt 与实现分离，L0 文件。优先级 P2。

### 4.6 debugger_system.txt

`DebuggerAgent` 读取的是 `code_generator_system`（debugger L80）。`config/prompts/debugger_system.txt` 无读取点。判定：死 Prompt。优先级 P1。

### 4.7 Reflector 配置

无类。判定：L0。优先级 P2。

### 4.8 记忆注入

`MemoryManager.get_context_for_agent` 无调用方。`_phase_memory` 只 load。`_memory_context` 无主路径赋值。`_post_process` 把错误记成“自动修复或跳过”（workflow L1669–L1673），解决方案字符串是常量，不是实际补丁。判定：写入是真的，读出影响生成是假的。L1。优先级 P2。

### 4.9 `write_project`

`scene_to_godot.write_project` 只被测试调用，主链用 `build_production_tscn`。判定：遗留入口，不是当前执行链。不要在架构说明里把它写成默认落盘。优先级 P2。

### 4.10 编译修复环

`_godot_compile_loop` 仅测试调用。判定：未接入执行链路。优先级 P0（若文档声称有闭环）。

### 4.11 HTTP/WS 客户端

`src/engine/godot/` 已无 `godot_http_client.py`、`godot_ws_client.py`。`tests/unit/test_scene_generation.py` 断言 http 客户端模块不存在。README 与 `CLAUDE.md` 仍列出这两个文件。判定：文档残留，代码已删除。优先级 P2（改文档，本次按任务不改业务代码，文档残留记在本报告）。

## 5. 异常被吃掉之后仍继续

| 位置 | 行为 | 风险 |
| --- | --- | --- |
| `workflow._gd_guard_scan` L223 `except: pass` | 闸门异常则不拦截 | 危险 API 扫描失败等于没扫描。失败开放是代码注释里的明确选择 |
| `workflow._requirement_analyzer_node` L348 | 异常后阶段仍是 requirement_analyzed | 下游不知道 spec 缺失原因 |
| `code_generator.run_pipeline` L810 `except: pass` | 统一验证异常被忽略 | 验证器导入失败时无 warning |
| `scene_generator` 模板/美术指导 `except` L191、L326 | 落到下一级模板 | 用户仍看到一份场景 |
| `MainReviewer` / `CodeReviewer` LLM `except` | 当没发现问题 | 模型故障变成审查通过 |
| 流式 `_phase_graph` | 图异常后继续后处理 | 客户端可能先看到 error 再看到 complete |

这些不是语法上的 `pass` 而已。它们改变了失败是否可见。

## 6. `NotImplementedError`（生产模块）

`src/models/audio_model.py`：

- OpenAI TTS、Edge TTS：`NotImplementedError`（约 L132–L136）
- ElevenLabs SFX（约 L239）
- Suno 音乐（约 L319）

调用方若把这些 provider 配进默认 TTS，会抛错进入 AudioGenerator 的 `error_log`，任务标 failed。这是诚实失败，不是伪成功。不要把“抛 NotImplementedError”误判成已实现。默认 stepfun TTS 路径另有实现，需有 key 才产生字节；无 key 时不应报告音频已生成。

`src/mcp/servers/engine_server.py` 的占位是返回 success，比 `NotImplementedError` 更严重，已列在 2.6。

## 7. 搜索命中但不应算作假功能

- `ThemeDB.fallback_font`、`fallback_audio`：Godot API 名称。
- `scene_to_godot._sanitize_node_name(..., fallback="GameScene")`：空名字替补，局部合理。
- Pydantic 校验器把非法枚举改成默认值：这是宽校验，不是 Mock。它会隐藏非法 IR，已在 Scene IR 结论里要求改为拒绝。
- 测试里的 `assert_true` 字面量只出现在生成器模板和测试期望中。
- `vector_store` 在 Qdrant 不可用时返回空列表：降级为“无检索”，不伪造相似代码。可接受，前提是不把 RAG 写成默认能力。

## 8. 结论

生产路径没有把 `LocalMockClient` 接到 Agent 上。伪实现的主体是：**兜底内容使用成功状态、跳过使用通过状态、占位工具返回 success、成功布尔不读引擎**。模板生成可以保留，但必须与 LLM 生成在元数据里分开，并且不能单独构成“验收通过”。
