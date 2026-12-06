# 测试真实性审计

审计日期：2026-12-02  
范围：`tests/` 下 79 个 Python 文件（含空的 `tests/e2e/__init__.py` 与包初始化文件）。  
本次没有为了审计去跑完整 pytest（任务要求只审计、不改业务源码；跑测试会写缓存和工程目录，且大量用例依赖本机 Godot/API）。结论来自测试代码在测什么，不来自“CI 是绿的”。

分类：

| 类型 | 定义 | 本仓库现状 |
| --- | --- | --- |
| Unit | 单模块，外部依赖替身或纯函数 | 主体，约 70+ 文件在 `tests/unit/` |
| Integration | 多模块一起跑，仍可无引擎 | `tests/integration/test_pipeline_smoke.py` 一个文件 |
| End-to-End | 从 API 到可玩的真实环境 | `tests/e2e/` 只有空 `__init__.py` |
| Real Engine | 调用本机 Godot 二进制 | 少数文件，`skipif` 在找不到二进制时跳过 |

Mock 测试通过不等于业务通过。下面按任务书的七个问题回答。

## 1. 是否大量依赖 Mock

是，在单元层。直接出现 mock/patch 字样的文件（ripgrep 计数）包括：

`test_llm_client.py`、`test_llm_health.py`、`test_adapters.py`、`test_runtime_smoke_workflow.py`、`test_visual_review.py`、`test_workflow_sandbox_routing.py`、`test_workflow_sandbox_lifecycle.py`、`test_audio_agent.py`、`test_db_session.py`、`test_cli.py`、`test_requirement_analyzer.py`、`test_sandbox_platform.py`、`test_playtest.py`、`test_result_contract.py` 等。

这本身合理：LLM 与子进程不该在每个单元测试里花真钱。不合理的是**缺少一层不替换引擎、不替换成功位的测试**，导致 Mock 绿了就被当成链路真实。

`tests/unit/test_llm_stub.py` 测的是 Stub 客户端会拒绝调用，这是在测测试开关，不是在测游戏。

`tests/unit/test_review_agents.py` 明确锁定重构前的行为：Refactor 不改内容、TestGenerator 生成占位、审查只看 TODO。文件头写着“行为保持性”。这类测试会在有人把占位改成真测试时变红，从而保护假实现。

## 2. 是否只检查返回值、不检查副作用

大量单元测试只断言字典字段。副作用检查存在，但是局部的：

- `tests/unit/test_scene_generation.py`、`test_p0_scene_ir_pipeline.py`：断言 `.tscn` 文本或 IR 结构，不启动 Godot 加载。
- `tests/integration/test_pipeline_smoke.py`：断言 `projects/<pid>/.scene_ir.json` 与场景文件落盘。配置把 `editor_path` 指到不存在的文件（L31–L41），并 `GAMEFORGE_LLM_STUB=1`。它证明离线模板链能写文件，不证明脚本可编译。
- `tests/unit/test_eval_artifacts.py`：用临时 JSON 喂 `evaluate_run`，测评分函数读文件，不生成游戏。
- `tests/unit/test_debugger_agent.py`：从文件名与 mock 计数看，修的是解析与历史结构。未见“写入错误脚本 → 真 Godot → 再读 stderr 消失”的断言（该文件只有 mock 相关命中 1 处，主体是对返回 dict 的断言）。

`generate_code_sync` 的 `success=True` 没有测试要求它在 `runnable=False` 时翻转。`tests/unit/test_api_contract.py` 更可能锁响应字段存在，而不是锁业务语义。把契约测试当成验收会固化伪成功。

## 3. 是否真正调用 Godot

部分测试会，并且可以跳过：

- `tests/unit/test_headless_compile.py` 文件头 L8–L9：找不到二进制就 skip，避免 CI 失败。真实用例带 `@pytest.mark.skipif(not NEED_ENGINE)`（L124、L141、L157）。同文件还直接调用 `_godot_compile_loop`（约 L191），说明修复环只被这个测试点名，不被应用主路径点名。
- `tests/unit/test_runtime_smoke.py`、`test_playtest.py`、`test_godot_session.py`：混合了纯函数与可选引擎。`test_runtime_smoke_workflow.py` 的 mock 计数高，工作流层用假冒烟结果驱动分支。
- `tests/unit/test_install_godot.py`：安装器逻辑，不等于生成的项目能打开。

默认 `pytest` 在没有 `GODOT_EDITOR_PATH` 的机器上会跳过真引擎用例并仍然采集通过。CI 绿灯不能解释成 Godot 已验收。

## 4. 是否验证生成的项目可以打开

没有一条默认必跑的测试执行：

`godot --headless --path <生成工程> res://scenes/main.tscn`

并断言退出码 0。

最接近的是：

- 集成冒烟确认文件在 `paths` 约定位置（`test_pipeline_smoke.py` `test_scene_files_written_into_project_dir`）。
- headless 编译测试在**有引擎且未跳过**时检查脚本。它不走 `/api/v1/generate_sync` 的完整产品入口。
- `scene_to_godot.write_project` 的测试（`test_baseline_checker.py`、`test_gd_guard.py`、`test_launch_kit.py`）调用的是遗留写盘函数，不是 `GameDevWorkflow._phase_godot`。

因此“项目能被 Godot 打开”没有被默认测试套件证明。

## 5. 是否验证游戏可以启动

`GodotRuntimeSmoke` 的单测可以在有引擎时跑若干帧。工作流测试用 mock 冒烟（`test_runtime_smoke_workflow.py`）。  
`playtest.enabled` 默认 false，试玩测试主要喂假帧或临时 report。  
没有任何 e2e 断言：玩家脚本在无头运行中发生位移、分数变化或胜负。

`runtime_smoke.py` 把缺引擎写成 `runnable=True`。若有测试断言“无引擎时工作流仍 runnable”，那是在锁定伪通过，需要改测试而不是改断言去迁就实现。审计时未把这类断言当成业务证明。

## 6. 是否验证修复前后错误确实变化

没有形成闭环的测试：

1. 准备一份 Godot 能稳定报出的 Parse Error；  
2. 记录 stderr；  
3. 调用 Debugger（可用录制好的模型响应，但复检必须是真引擎）；  
4. 断言同一错误签名消失，且 `fix_history.success` 仅在消失后为 true。

现有 debugger 测试锁定的是“解析到代码块则 success=True”这一**当前有缺陷的契约**。保留该断言会阻止 P0 修复。修改实现时要同步改这组测试，否则测试在保护错误语义。

gd-guard 测试（`test_gd_guard.py`）会扫描 `write_project` 产出的工程，能证明危险 API 规则对这份运行时脚本有效。它不证明生成器产出的玩家脚本经过了同一扫描后才被标完成。

## 7. 是否验证完整工作流

`tests/integration/test_pipeline_smoke.py` 是唯一的多阶段工作流测试。它的夹具：

- `GAMEFORGE_LLM_STUB=1`：所有 `llm.chat` 抛错，Agent 走模板/关键词；
- `editor_path` 指向 `tmp_path/no_godot`；
- `recipes.enabled: False`（生产默认却是 True，测试与生产默认不一致）；
- `auto_build_scene: True`（生产 Agent 默认 False，又不一致）；
- `runtime_smoke.skip_when_unavailable: True`。

断言是：有 GDM、有任务、有 `.gd`、有 `.scene_ir.json`、场景文件写入项目目录。  
这是**离线模板链的冒烟**，价值在于防止导入崩溃和路径回退。它不覆盖 LLM JSON、引擎退出码、审查拦截、修复复检。

`tests/e2e/` 无用例。`tests/test_mcp_integration.py` 在 `tests/` 根目录，测 MCP 客户端/工具契约，结合 engine server 的占位实现，不能当作场景已构建。

## 8. 与生产默认不一致的测试配置

| 项 | 生产默认 | 集成冒烟夹具 |
| --- | --- | --- |
| LLM | 真客户端，失败才兜底 | Stub，必然兜底 |
| recipes | 缺省开启（代码默认 True） | 关闭 |
| auto_build_scene | Agent 默认 False，yaml 未配置 | True |
| sandbox | yaml `enabled: false` | False（一致） |
| playtest | yaml false | 未开启 |

测试通过的是一条比生产更“离线”、又比生产更“强制写 tscn”的配置。两套默认不能互相证明。

## 9. 分项结论（十字段）

### 9.1 单元测试套件

- 功能名称：`tests/unit`
- 相关文件和函数：上表各 `test_*.py`
- 实际调用链：pytest 导入被测函数，外部 I/O 多被替换
- 当前真实实现情况：能锁定纯函数、reducer、模板字符串、安全过滤
- 真实性等级：对纯函数是 L2 的测试；对被测业务的验收等级不超过被测代码本身
- 存在的问题：行为保持性测试把 L1 行为冻住
- 问题产生的原因：重构拆类时要求字节级兼容
- 需要怎样修改：给占位行为的测试改名为 `test_current_placeholder_behavior` 并在路线图完成后删除；新增引擎断言
- 修改后的验收标准：CI 分两个 job：`unit` 可无 Godot；`engine` 无 Godot 时失败而不是 skip（或单独的 required check）
- 优先级：P0（拆分 CI 语义）/ P1（改保持性测试）
- 启用：开发默认会跑 unit

### 9.2 离线全链路

- 功能名称：`TestOfflineSmoke`
- 相关文件和函数：`tests/integration/test_pipeline_smoke.py`
- 实际调用链：`GameDevWorkflow.run` + Stub LLM
- 当前真实实现情况：验证文件落盘与不崩溃
- 真实性等级：L2（对“离线能写文件”）
- 存在的问题：名称容易被读成端到端验收
- 问题产生的原因：需要一条无密钥的回归
- 需要怎样修改：测试名和文档写明“模板降级落盘”。另加真引擎作业
- 修改后的验收标准：该测试失败只阻断“离线草稿”回归，不作为发布验收
- 优先级：P1
- 启用：集成测试

### 9.3 真引擎测试

- 功能名称：headless / smoke / playtest 可选用例
- 相关文件和函数：`tests/unit/test_headless_compile.py` 等
- 实际调用链：本机 Godot 子进程，缺二进制 skip
- 当前真实实现情况：开发者机器上可能真的跑过
- 真实性等级：用例本身可以是 L2；在默认 CI 中是可选
- 存在的问题：skip 被计为通过
- 问题产生的原因：不把 Godot 当 CI 依赖
- 需要怎样修改：发布流水线安装 Godot，并设置该 job 为必过
- 修改后的验收标准：去掉二进制后该 job 红，而不是 0 个失败
- 优先级：P0
- 启用：仅当环境有引擎，否则跳过

### 9.4 端到端

- 功能名称：E2E
- 相关文件和函数：`tests/e2e/__init__.py` 空文件
- 实际调用链：无
- 当前真实实现情况：目录占位
- 真实性等级：L0
- 存在的问题：没有从 HTTP 到可启动场景的测试
- 问题产生的原因：只建了包
- 需要怎样修改：一条测试调用 `generate_code_sync` 的处理函数，使用录制 LLM 响应或模板模式，但 Godot 必须是真的，并断言 `business_ok` 与退出码一致
- 修改后的验收标准：上述测试在发布 job 必过
- 优先级：P0
- 启用：未接入

## 10. 不能从现有测试推出的结论

- 不能推出审查 Agent 会发现逻辑错误。  
- 不能推出重构改变了代码。  
- 不能推出 GUT 跑过。  
- 不能推出编译修复环在用户请求里执行。  
- 不能推出评测分数与 Godot 结果相关。  
- 不能推出 `success=True` 的项目能打开。  

能推出的只有：大量纯函数和模板写盘在无引擎、无密钥时不抛异常；真引擎用例存在但默认可跳过。
