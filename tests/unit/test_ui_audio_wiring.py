"""期二·项2 接线测试：ui/audio 任务走真实专家 Agent，不再"跳过但标记完成"。

历史坑（M2-02/M4-02）：planner 会按 GDM 生成 type=ui 的任务，但
_code_generator_node 对所有非 code 任务统一返回 docs/<id>.md 占位产物
标记完成——任务清单显示"完成"，实际什么都没生成。音频任务则从未出现在
任务清单里（planner 不创建）。

本测试锁定：
1. planner：GDM 含音频需求 → 任务清单出现 audio 任务（assigned_agent=audio_generator）
2. planner：无音频需求 → 不出 audio 任务；ui 模块任务 assigned_agent=ui_generator
3. workflow._code_generator_node：ui/audio 任务分派给对应专家 Agent，
   产物入 state、任务标记 completed
4. code 任务仍走 code_generator.run_pipeline（不回归）
5. 专家失败（error_log）→ 任务标记 failed 而不是 completed（不假装完成）
"""
import asyncio

import pytest

from src.agents.planner import PlannerAgent
from src.core.graph.workflow import GameDevWorkflow


def _minimal_cfg():
    return {
        "godot": {"editor_path": "", "project_path": "", "compile_mode": "auto", "auto_build_scene": False},
        "sandbox": {"enabled": False},
        "recipes": {"enabled": False},
        "runtime_smoke": {"skip_when_unavailable": True},
    }


class _StubSpecialist:
    """记录调用的替身专家：execute() 返回预设结果或抛预设异常。"""

    def __init__(self, result=None, exc=None):
        self.result = result if result is not None else {}
        self.exc = exc
        self.calls = []

    async def execute(self, state, **kwargs):
        self.calls.append(state)
        if self.exc is not None:
            raise self.exc
        return self.result


class _StubCodeGenerator:
    def __init__(self, result=None):
        self.result = result if result is not None else {"current_phase": "code_generated"}
        self.calls = []

    async def run_pipeline(self, state):
        self.calls.append(state)
        return self.result


# ─── planner：任务清单里的 ui/audio 任务 ────────────────────


class TestPlannerTaskTypes:
    def test_audio_task_created_when_gdm_has_audio(self):
        agent = PlannerAgent({})
        tasks = agent._plan_from_gdm({
            "code_modules": [
                {"module_name": "PlayerController", "dependencies": [],
                 "target_game_objects": ["Player"]},
            ],
            "entities": [{"name": "Player", "role": "player"}],
            "scenes": [],
            "dialogues": [{"speaker": "npc", "text": "hi"}],
            "sfx": [{"name": "jump", "description": "jump sound"}],
        })

        audio_tasks = [t for t in tasks if t["type"] == "audio"]
        assert len(audio_tasks) == 1, "GDM 有音频需求时任务清单必须出现 audio 任务"
        task = audio_tasks[0]
        assert task["assigned_agent"] == "audio_generator"
        assert task["status"] == "pending"
        assert task["id"] not in {t["id"] for t in tasks if t is not task}, "任务 id 不得重复"

    def test_no_audio_task_without_audio_needs(self):
        agent = PlannerAgent({})
        tasks = agent._plan_from_gdm({
            "code_modules": [
                {"module_name": "PlayerController", "dependencies": [],
                 "target_game_objects": ["Player"]},
            ],
            "entities": [{"name": "Player", "role": "player"}],
            "scenes": [],
        })
        assert not [t for t in tasks if t["type"] == "audio"], "无音频需求不应出 audio 任务"

    def test_ui_module_task_assigned_to_ui_generator(self):
        agent = PlannerAgent({})
        tasks = agent._plan_from_gdm({
            "code_modules": [
                {"module_name": "UIManager", "dependencies": [],
                 "target_game_objects": ["MainMenu"]},
            ],
            "entities": [{"name": "MainMenu", "role": "ui"}],
            "scenes": [],
        })
        ui_tasks = [t for t in tasks if t["type"] == "ui"]
        assert len(ui_tasks) == 1
        assert ui_tasks[0]["assigned_agent"] == "ui_generator"


# ─── workflow：_code_generator_node 按任务类型派活 ──────────


def _state_with_task(task_id, task_type):
    return {
        "task_plan": [
            {"id": task_id, "type": task_type, "status": "pending", "name": task_type},
            {"id": "task_002", "type": "code", "status": "pending", "name": "other"},
        ],
        "current_task_id": task_id,
        "project_context": {"requirements": "x", "project_name": "wiring_test"},
    }


class TestWorkflowDispatch:
    def test_ui_task_dispatched_to_ui_generator(self):
        wf = GameDevWorkflow(_minimal_cfg())
        stub = _StubSpecialist({
            "ui_scenes": {"MainMenu": {"name": "MainMenu"}},
            "code_generated": {"scenes/ui/MainMenu.tscn": "[gd_scene]"},
            "message_bus": [{"type": "ui_generated"}],
        })
        wf.ui_generator = stub

        out = asyncio.run(wf._code_generator_node(_state_with_task("task_001", "ui")))

        assert len(stub.calls) == 1, "ui 任务必须调 ui_generator.execute"
        assert out["ui_scenes"] == {"MainMenu": {"name": "MainMenu"}}
        assert out["code_generated"] == {"scenes/ui/MainMenu.tscn": "[gd_scene]"}
        task = next(t for t in out["task_plan"] if t["id"] == "task_001")
        assert task["status"] == "completed", "真实产物落地后任务才能标记完成"

    def test_audio_task_dispatched_to_audio_generator(self):
        wf = GameDevWorkflow(_minimal_cfg())
        stub = _StubSpecialist({
            "audio_assets": {"dialogue_000": {"name": "dialogue_000"}},
            "message_bus": [{"type": "audio_generated"}],
        })
        wf.audio_generator = stub

        out = asyncio.run(wf._code_generator_node(_state_with_task("task_001", "audio")))

        assert len(stub.calls) == 1, "audio 任务必须调 audio_generator.execute"
        assert out["audio_assets"] == {"dialogue_000": {"name": "dialogue_000"}}
        task = next(t for t in out["task_plan"] if t["id"] == "task_001")
        assert task["status"] == "completed"

    def test_code_task_still_goes_through_pipeline(self):
        wf = GameDevWorkflow(_minimal_cfg())
        code_stub = _StubCodeGenerator({"current_phase": "code_generated", "code_generated": {"a.gd": "x"}})
        ui_stub = _StubSpecialist()
        audio_stub = _StubSpecialist()
        wf.code_generator = code_stub
        wf.ui_generator = ui_stub
        wf.audio_generator = audio_stub

        out = asyncio.run(wf._code_generator_node(_state_with_task("task_001", "code")))

        assert len(code_stub.calls) == 1, "code 任务仍走 run_pipeline"
        assert not ui_stub.calls and not audio_stub.calls, "code 任务不得惊动专家"
        assert out["current_phase"] == "code_generated"

    def test_specialist_error_marks_task_failed_not_completed(self):
        """专家报错时任务标 failed——而不是 completed（那正是旧的假装完成）。"""
        wf = GameDevWorkflow(_minimal_cfg())
        wf.ui_generator = _StubSpecialist({"ui_scenes": {}, "error_log": ["UIGenerator error: boom"]})

        out = asyncio.run(wf._code_generator_node(_state_with_task("task_001", "ui")))

        task = next(t for t in out["task_plan"] if t["id"] == "task_001")
        assert task["status"] == "failed"
        assert "boom" in " ".join(out.get("error_log", []))

    def test_specialist_exception_returns_error_phase(self):
        wf = GameDevWorkflow(_minimal_cfg())
        wf.audio_generator = _StubSpecialist(exc=RuntimeError("model down"))

        out = asyncio.run(wf._code_generator_node(_state_with_task("task_001", "audio")))

        assert out["current_phase"] == "error"
        assert any("model down" in e for e in out.get("error_log", []))

    def test_empty_specialist_result_still_completes(self):
        """GDM 没有 UI 需求时专家返回空产物——无内容可生成，完成即正确。"""
        wf = GameDevWorkflow(_minimal_cfg())
        wf.ui_generator = _StubSpecialist({"ui_scenes": {}})

        out = asyncio.run(wf._code_generator_node(_state_with_task("task_001", "ui")))

        task = next(t for t in out["task_plan"] if t["id"] == "task_001")
        assert task["status"] == "completed"
        assert not out.get("error_log")
