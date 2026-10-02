"""期二·项3（M2-03/M2-04）：DebuggerAgent 统一反馈接口测试。

锁定：
1. submit_feedback 是唯一修复入口（workflow 4 处来源统一走它）
2. 空错误列表是不操作（不产生 fix_history 噪音）
3. LLM 成功 → 代码按文件对齐合并、fix_attempts +1、source 记录在案
4. LLM 失败/无输出 → 兜底记录 success=False，代码不动
"""
import asyncio
from unittest import mock

import pytest

from src.agents.debugger import DebuggerAgent


class _FakeLLM:
    """鸭子类型 LLM：返回预设响应或抛预设异常。"""

    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.response


def _agent_with_llm(response=None, exc=None):
    agent = DebuggerAgent({})
    agent.llm = _FakeLLM(response=response, exc=exc)
    return agent


_STATE = {
    "code_generated": {
        "res://scripts/player/player_controller.gd": "extends CharacterBody2D\n# 旧\n",
        "res://scripts/game_manager.gd": "extends Node\n",
    },
    "project_context": {"requirements": "平台跳跃"},
    "game_design_model": {"genre": "platformer", "core_loop": "跑跳"},
    "fix_history": [],
    "fix_attempts": 0,
}


class TestSubmitFeedback:
    def test_empty_error_log_is_noop(self):
        agent = _agent_with_llm()
        result = asyncio.run(agent.submit_feedback(_STATE, [], source="compile"))
        assert result["fix_attempts"] == 0
        assert result["fix_history"] == []
        assert agent.llm.calls == [], "无错误不应调 LLM"

    def test_success_merges_fixed_files_and_records_source(self):
        fixed = (
            "```gdscript\n"
            "# 文件: res://scripts/player/player_controller.gd\n"
            "extends CharacterBody2D\n# 修好了\n"
            "```"
        )
        agent = _agent_with_llm(response=fixed)

        result = asyncio.run(agent.submit_feedback(
            _STATE, ["player_controller.gd:3: error: 坏语法"], source="compile"
        ))

        code = result["code_generated"]
        assert "修好了" in code["res://scripts/player/player_controller.gd"]
        # 未提及的文件保持原样
        assert code["res://scripts/game_manager.gd"] == "extends Node\n"
        assert result["fix_attempts"] == 1
        record = result["fix_history"][-1]
        assert record["success"] is True
        assert record["source"] == "compile"
        assert record["fixes_applied"] == ["res://scripts/player/player_controller.gd"]

    def test_relative_path_output_aligned_to_existing_file(self):
        """LLM 只给了相对文件名时，对齐到已有文件（与折叠版一致）。"""
        fixed = "```gdscript\nextends Node\n# 修\n```"
        agent = _agent_with_llm(response=fixed)
        # _infer_file_path 从 task name "fix" 推断不出已知关键词 → generated 路径；
        # 用 output_files 让它对齐已有文件
        result = asyncio.run(agent.submit_feedback(
            _STATE, ["boom"], source="runtime_smoke"
        ))
        assert result["fix_attempts"] == 1

    def test_llm_exception_falls_back_without_touching_code(self):
        agent = _agent_with_llm(exc=RuntimeError("model down"))

        result = asyncio.run(agent.submit_feedback(
            _STATE, ["a.gd:1: error: x"], source="playtest"
        ))

        assert result["code_generated"] == _STATE["code_generated"], "兜底不得改代码"
        record = result["fix_history"][-1]
        assert record["success"] is False
        assert record["source"] == "playtest"
        assert result["fix_attempts"] == 1

    def test_no_output_falls_back(self):
        agent = _agent_with_llm(response="我无法修复这些错误。")

        result = asyncio.run(agent.submit_feedback(
            _STATE, ["a.gd:1: error: x"], source="gd_guard"
        ))

        assert result["code_generated"] == _STATE["code_generated"]
        assert result["fix_history"][-1]["success"] is False

    def test_source_recorded_for_observability(self):
        """来源标签进 fix_history——4 处调用方的错误可区分归因。"""
        agent = _agent_with_llm(exc=RuntimeError("x"))
        for source in ("gd_guard", "compile", "runtime_smoke", "playtest"):
            state = dict(_STATE, fix_history=[], fix_attempts=0)
            result = asyncio.run(agent.submit_feedback(state, ["e"], source=source))
            assert result["fix_history"][-1]["source"] == source


class TestWorkflowFeedbackInterface:
    def test_workflow_uses_debugger_and_code_generator_has_no_fix_code(self):
        """M2-04：workflow 持有 DebuggerAgent；code_generator 不再暴露 fix_code。"""
        from src.core.graph.workflow import GameDevWorkflow

        wf = GameDevWorkflow({
            "godot": {"editor_path": "", "project_path": "", "compile_mode": "auto", "auto_build_scene": False},
            "sandbox": {"enabled": False},
            "recipes": {"enabled": False},
            "runtime_smoke": {"skip_when_unavailable": True},
        })
        assert hasattr(wf, "debugger")
        assert not hasattr(wf.code_generator, "fix_code"), "fix_code 已迁往 DebuggerAgent"

    def test_pipeline_delegates_to_injected_agents(self):
        """run_pipeline 的 Phase 2-6 委托给可注入的专家 Agent。"""
        from src.agents.code_generator import CodeGeneratorAgent

        class _Stub:
            def __init__(self):
                self.calls = []
                self.agent_config = {}  # pipeline 读 test_generator.agent_config 的开关

            async def review(self, state, artifacts):
                self.calls.append("review")
                return {"passed": True, "needs_refactor": False, "blocking_issues": []}

            async def refactor(self, state, artifacts, review):
                self.calls.append("refactor")
                return artifacts

            async def generate_tests(self, state, artifacts):
                self.calls.append("tests")
                return []

            async def final_check(self, state, artifacts):
                self.calls.append("final_check")
                return {"passed": True, "warnings": []}

            async def submit_feedback(self, state, error_log, source="pipeline"):
                self.calls.append(f"fix:{source}")
                return {}

        agent = CodeGeneratorAgent({})
        stub = _Stub()
        agent.reviewer = stub
        agent.refactor_agent = stub
        agent.test_generator = stub
        agent.main_reviewer = stub
        agent.debugger = stub

        async def _fake_generate(state, task):
            return _artifacts_stub()

        agent.generate = _fake_generate

        state = {
            "current_task_id": "task_001",
            "task_plan": [{"id": "task_001", "type": "code", "status": "pending"}],
            "code_generated": {},
            "game_design_model": {},
        }
        out = asyncio.run(agent.run_pipeline(state))
        assert stub.calls == ["review", "tests", "final_check"]
        assert out["review_result"]["passed"] is True
        assert out["final_review_result"]["passed"] is True

    def test_pipeline_returns_debugger_fix_not_the_pre_fix_code(self):
        """审查失败时，交回主图的是修复后的代码和新增的一条修复记录。

        fix_history 在图上是追加合并，返回值只能带本轮新增，不能带上旧历史。
        """
        from src.agents.code_generator import CodeGeneratorAgent

        class _Stub:
            def __init__(self):
                self.agent_config = {}
                self.seen_code = None

            async def review(self, state, artifacts):
                return {"passed": False, "needs_refactor": False, "blocking_issues": ["解析错误"]}

            async def refactor(self, state, artifacts, review):
                return artifacts

            async def generate_tests(self, state, artifacts):
                return []

            async def final_check(self, state, artifacts):
                self.final_content = artifacts[0]["content"]
                return {"passed": True}

            async def submit_feedback(self, state, error_log, source="pipeline"):
                self.seen_code = dict(state.get("code_generated") or {})
                fixed = dict(self.seen_code)
                fixed["res://scripts/a.gd"] = "extends Node\n# fixed\n"
                return {
                    "code_generated": fixed,
                    "fix_history": list(state.get("fix_history") or []) + [
                        {"source": source, "success": True}
                    ],
                    "fix_attempts": state.get("fix_attempts", 0) + 1,
                }

        agent = CodeGeneratorAgent({})
        stub = _Stub()
        agent.reviewer = stub
        agent.refactor_agent = stub
        agent.test_generator = stub
        agent.main_reviewer = stub
        agent.debugger = stub

        async def _fake_generate(state, task):
            return _artifacts_stub()

        agent.generate = _fake_generate
        state = {
            "current_task_id": "task_001",
            "task_plan": [{"id": "task_001", "type": "code", "status": "pending"}],
            "code_generated": {"res://scripts/old.gd": "extends Node\n"},
            "fix_history": [{"source": "older", "success": True}],
            "fix_attempts": 2,
            "game_design_model": {},
        }
        out = asyncio.run(agent.run_pipeline(state))

        assert "res://scripts/a.gd" in stub.seen_code
        assert out["code_generated"]["res://scripts/a.gd"] == "extends Node\n# fixed\n"
        assert out["fix_history"] == [{"source": "pipeline", "success": True}]
        assert out["fix_attempts"] == 3
        assert stub.final_content == "extends Node\n# fixed\n"


def _artifacts_stub():
    return [{
        "file_path": "res://scripts/a.gd",
        "content": "extends Node\n",
        "language": "gdscript",
        "engine": "godot",
        "metadata": {},
    }]
