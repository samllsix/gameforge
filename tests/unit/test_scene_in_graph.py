"""期二·项4（M2-06）：scene 任务归队——场景生成走图内分发而非图外并行。

历史问题：planner 生成的 scene 任务落在 code_generator 的非代码占位分支
（docs/<id>.md 假装完成），而真正的场景生成在 LangGraph 之外用
create_task 并行跑，跑完再把 scene_* 字段从外层 dict 合并回图状态——
双份真相源 + 合并 hack。本测试锁定归队后的契约：
1. scene 任务经 _code_generator_node 分派给 scene_generator，产物字段
   经图通道回传（scene_ir/scene_compile_events 等新增通道）
2. 场景事件缓冲进 state.scene_events，由流式包装层回放（IR 落盘仍先于
   scene_complete/scene_skipped 事件）
3. scene 失败 → 任务标 failed 而不是 completed
4. planner 总是创建 scene 任务（与 documentation 任务同理），保证每条
   计划都有场景生成驱动
5. _post_process 已无 scene_task 参数（图外并行时代的收口逻辑与死分支一并删除）
"""
import asyncio

import pytest

from src.agents.planner import PlannerAgent
from src.core.graph.workflow import GameDevWorkflow


@pytest.fixture(autouse=True)
def _redirect_projects_root(monkeypatch, tmp_path):
    """测试产物不得写进仓库 projects/（历史污染教训）。"""
    from src.core import paths

    monkeypatch.setattr(paths, "PROJECTS_ROOT", tmp_path / "projects")


def _minimal_cfg():
    return {
        "godot": {"editor_path": "", "project_path": "", "compile_mode": "auto", "auto_build_scene": False},
        "sandbox": {"enabled": False},
        "recipes": {"enabled": False},
        "runtime_smoke": {"skip_when_unavailable": True},
    }


class _StubSceneGenerator:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def execute(self, state, **kwargs):
        self.calls.append(state)
        return self.result


def _state_with_scene_task():
    return {
        "task_plan": [
            {"id": "task_001", "type": "code", "status": "completed", "name": "code"},
            {"id": "task_002", "type": "scene", "status": "pending", "name": "场景"},
        ],
        "current_task_id": "task_002",
        "project_context": {"requirements": "平台跳跃", "project_name": "scene_in_graph"},
        "code_generated": {},
    }


class TestSceneTaskDispatch:
    def test_scene_task_dispatched_to_scene_generator(self):
        wf = GameDevWorkflow(_minimal_cfg())
        stub = _StubSceneGenerator({
            "scene_status": "built",
            "scene_description": {"game_objects": [{"name": "Player"}]},
            "scene_path": "res://scenes/Main.tscn",
            "scene_ir": {"genre": "platformer", "entities": []},
            "compile_errors": [],
        })
        wf.scene_generator = stub

        out = asyncio.run(wf._code_generator_node(_state_with_scene_task()))

        assert len(stub.calls) == 1, "scene 任务必须调 scene_generator.execute"
        assert out["scene_status"] == "built"
        assert out["scene_ir"] == {"genre": "platformer", "entities": []}
        assert out["scene_path"] == "res://scenes/Main.tscn"
        task = next(t for t in out["task_plan"] if t["id"] == "task_002")
        assert task["status"] == "completed"

    def test_scene_events_buffered_for_streaming_replay(self):
        """scene_start/complete 等事件缓冲进 scene_events（流式层回放用）。"""
        wf = GameDevWorkflow(_minimal_cfg())
        stub = _StubSceneGenerator({
            "scene_status": "skipped",
            "scene_skip_reason": "auto_build_disabled",
            "scene_description": {"game_objects": []},
            "scene_ir": {"genre": "platformer"},
            "message": "skipped",
        })
        wf.scene_generator = stub

        out = asyncio.run(wf._code_generator_node(_state_with_scene_task()))

        kinds = [e["type"] for e in out["scene_events"]]
        assert "scene_start" in kinds and "scene_skipped" in kinds
        # 事件顺序：start 在前，终态事件在后
        assert kinds.index("scene_start") < kinds.index("scene_skipped")

    def test_scene_error_marks_task_failed(self):
        wf = GameDevWorkflow(_minimal_cfg())
        stub = _StubSceneGenerator({
            "scene_status": "error",
            "scene_error": "boom",
        })
        wf.scene_generator = stub

        out = asyncio.run(wf._code_generator_node(_state_with_scene_task()))

        task = next(t for t in out["task_plan"] if t["id"] == "task_002")
        assert task["status"] == "failed", "场景失败不得标记完成"
        assert out["scene_error"] == "boom"

    def test_scene_description_lands_in_code_generated(self):
        """scenes/scene_description.json 进 code_generated——下游校验/导出依赖它。"""
        wf = GameDevWorkflow(_minimal_cfg())
        stub = _StubSceneGenerator({
            "scene_status": "built",
            "scene_description": {"game_objects": [{"name": "Player"}]},
            "scene_path": "res://scenes/Main.tscn",
        })
        wf.scene_generator = stub

        out = asyncio.run(wf._code_generator_node(_state_with_scene_task()))

        assert "scenes/scene_description.json" in out.get("code_generated", {})

    def test_scene_exception_marks_task_failed_with_event(self):
        """scene_generator 抛异常 → _run_scene_generation 兜底为 scene_status=error，
        任务标 failed 且 scene_error 事件缓冲（不冒泡成节点 error——场景失败
        不应打断整条工作流，与图外并行时代的降级语义一致）。"""
        wf = GameDevWorkflow(_minimal_cfg())
        stub = _StubSceneGenerator({})
        stub.execute = _raising_execute
        wf.scene_generator = stub

        out = asyncio.run(wf._code_generator_node(_state_with_scene_task()))

        task = next(t for t in out["task_plan"] if t["id"] == "task_002")
        assert task["status"] == "failed"
        assert any(e["type"] == "scene_error" for e in out["scene_events"])
        assert "model down" in (out.get("scene_error") or "")


async def _raising_execute(state, **kwargs):
    raise RuntimeError("model down")


class TestBuiltSceneHandoff:
    def test_built_status_still_writes_project_and_scripts(self):
        """scene_status=built 不再跳过工程交接：补 project.godot、落下生成脚本、scene_path 改为 res://。"""
        from src.core import paths
        from src.core.graph.workflow import _PipelineContext

        wf = GameDevWorkflow(_minimal_cfg())
        pid = "built_handoff"
        project = paths.ensure_project_dir(pid)
        (project / "scenes").mkdir(parents=True, exist_ok=True)
        (project / "scenes" / "main.tscn").write_text("[gd_scene format=3]\n", encoding="utf-8")
        state = {
            "project_context": {"project_name": pid, "requirements": "平台跳跃", "engine": "godot"},
            "scene_status": "built",
            "scene_path": r"D:\abs\GameScene.tscn",
            "code_generated": {
                "res://scripts/player/player_controller.gd": "extends CharacterBody2D\n",
            },
        }
        ctx = _PipelineContext(state, None, False, 0)
        asyncio.run(wf._phase_godot(ctx))

        text = (project / "project.godot").read_text(encoding="utf-8")
        assert 'run/main_scene="res://scenes/main.tscn"' in text
        script = project / "scripts" / "player" / "player_controller.gd"
        assert script.read_text(encoding="utf-8") == "extends CharacterBody2D\n"
        assert state["scene_path"] == "res://scenes/main.tscn"


class TestStateChannels:
    def test_declared_channels_survive_one_node(self):
        """scene_path / review_result / asset_plan 是图通道，节点返回后还在。"""
        from langgraph.graph import END, StateGraph

        from src.core.state.game_state import GameDevState

        def _node(state):
            return {
                "scene_path": "res://scenes/main.tscn",
                "review_result": {"passed": True},
                "final_review_result": {"passed": True},
                "asset_plan": {"sprites": ["player"]},
            }

        graph = StateGraph(GameDevState)
        graph.add_node("n", _node)
        graph.set_entry_point("n")
        graph.add_edge("n", END)
        out = asyncio.run(graph.compile().ainvoke({
            "task_plan": [],
            "current_task_id": None,
            "code_generated": {},
            "current_phase": "initialized",
            "is_complete": False,
            "project_context": {},
            "scene_status": "pending",
        }))
        assert out["scene_path"] == "res://scenes/main.tscn"
        assert out["review_result"]["passed"] is True
        assert out["final_review_result"]["passed"] is True
        assert out["asset_plan"]["sprites"] == ["player"]


class TestPlannerAlwaysCreatesSceneTask:
    def test_scene_task_present_without_scenes_field(self):
        """GDM 没有 scenes 字段时也建 scene 任务——场景生成由需求+GDM 驱动。"""
        agent = PlannerAgent({})
        tasks = agent._plan_from_gdm({
            "code_modules": [
                {"module_name": "PlayerController", "dependencies": [],
                 "target_game_objects": ["Player"]},
            ],
            "entities": [{"name": "Player", "role": "player"}],
        })
        scene_tasks = [t for t in tasks if t["type"] == "scene"]
        assert len(scene_tasks) == 1
        assert scene_tasks[0]["assigned_agent"] == "scene_generator"

    def test_scene_task_ids_unique_with_audio(self):
        agent = PlannerAgent({})
        tasks = agent._plan_from_gdm({
            "code_modules": [
                {"module_name": "A", "dependencies": [], "target_game_objects": []},
                {"module_name": "B", "dependencies": [], "target_game_objects": []},
            ],
            "entities": [],
            "scenes": [{"scene_name": "S1"}],
            "sfx": [{"name": "jump"}],
        })
        ids = [t["id"] for t in tasks]
        assert len(ids) == len(set(ids)), f"任务 id 重复: {ids}"
        types = [t["type"] for t in tasks]
        assert types.count("scene") == 1 and types.count("audio") == 1


class TestPostProcessSceneTaskRemoved:
    def test_post_process_takes_no_scene_task(self):
        """图内分发后不存在图外场景任务，_post_process 不应再有 scene_task 参数。"""
        import inspect

        params = inspect.signature(GameDevWorkflow._post_process).parameters
        assert "scene_task" not in params, "死参数 scene_task 应已删除"
        assert list(params) == ["self", "state", "event_callback"]

    def test_post_process_runs_without_scene_task(self, monkeypatch):
        """只传 state 即可正常跑完，且不会把 scene_status 误标成 error。"""
        wf = GameDevWorkflow(_minimal_cfg())
        wf._sanitize_scene_scripts = lambda state: None
        wf._add_project_artifacts = lambda state: None
        wf._sandbox_sync_code_generated = lambda state, payload: None
        wf.memory = type("M", (), {"project_memory": type("PM", (), {"save": lambda self: None})()})()

        import src.utils.unified_validator as uv
        monkeypatch.setattr(uv, "validate_all", lambda **kw: type(
            "V", (), {"has_errors": False, "errors": [], "to_dict": lambda self: {}}
        )())

        state = {"code_generated": {}, "task_plan": [], "project_context": {}}
        asyncio.run(wf._post_process(state))
        assert state.get("scene_status") != "error", "无 scene_task 时不得被当成场景任务失败"


class TestSceneEventReplay:
    def test_replay_emits_buffered_events_in_order(self):
        wf = GameDevWorkflow(_minimal_cfg())
        seen = []

        async def cb(event_type, data):
            seen.append((event_type, data))

        buffered = [
            {"type": "scene_start", "data": {"message": "正在生成 Godot 场景..."}},
            {"type": "scene_complete", "data": {"message": "done", "project_id": "p"}},
        ]
        asyncio.run(wf._replay_scene_events(buffered, cb))

        assert seen == [
            ("scene_start", {"message": "正在生成 Godot 场景..."}),
            ("scene_complete", {"message": "done", "project_id": "p"}),
        ]

    def test_replay_tolerates_empty_and_malformed(self):
        wf = GameDevWorkflow(_minimal_cfg())
        seen = []

        async def cb(event_type, data):
            seen.append((event_type, data))

        asyncio.run(wf._replay_scene_events([], cb))
        asyncio.run(wf._replay_scene_events([{"type": "scene_error"}, {"data": {}}], cb))
        assert [t for t, _ in seen] == ["scene_error"]
