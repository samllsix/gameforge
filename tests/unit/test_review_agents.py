"""期二·项3（M2-03）：五个审核/修复角色独立成 Agent 的行为保持性测试。

这些用例锁定的是"接生"前后的行为契约——从 code_generator 折叠方法搬到
独立 Agent，输入输出必须逐字段一致，否则属于悄悄改行为。
"""
import asyncio

import pytest

from src.agents.code_reviewer import CodeReviewerAgent
from src.agents.main_reviewer import MainReviewerAgent
from src.agents.refactor import RefactorAgent
from src.agents.test_generator import TestGeneratorAgent


def _art(path, content):
    return {"file_path": path, "content": content, "language": "gdscript", "engine": "godot"}


class TestCodeReviewerAgent:
    def test_fast_static_flags_todo_and_missing_extends(self):
        agent = CodeReviewerAgent({})
        artifacts = [
            _art("res://scripts/a.gd", "extends Node\nfunc f():\n\t# TODO: 实现\n\tpass\n"),
            _art("res://scripts/b.gd", "func f():\n\tpass\n"),  # 缺 extends/class_name
        ]
        result = asyncio.run(agent.review({}, artifacts))

        messages = [i["message"] for i in result["issues"]]
        assert any("TODO" in m for m in messages)
        assert any("extends" in m for m in messages)
        # 缺 extends 是 medium → 不通过且需要重构
        assert result["passed"] is False
        assert result["needs_refactor"] is True

    def test_clean_code_passes(self):
        agent = CodeReviewerAgent({})
        # 注意：不能含 "pass\n"——静态检查对空实现一律记 issue（与原实现一致）
        artifacts = [_art("res://scripts/a.gd", "extends Node\n\nfunc _ready() -> void:\n\tprint(\"hi\")\n")]
        result = asyncio.run(agent.review({}, artifacts))
        assert result["passed"] is True
        assert result["needs_refactor"] is False
        assert result["score"] == 100

    def test_non_gd_files_skip_extends_check(self):
        """.tscn 等非 .gd 产物不做 extends 检查（与折叠版一致）。"""
        agent = CodeReviewerAgent({})
        artifacts = [_art("res://scenes/main.tscn", "[gd_scene format=3]\n")]
        result = asyncio.run(agent.review({}, artifacts))
        assert result["passed"] is True

    def test_llm_review_disabled_by_default(self):
        """默认不调 LLM——离线测试也必须确定。"""
        agent = CodeReviewerAgent({})
        artifacts = [_art("res://scripts/a.gd", "extends Node\n")]
        # 即使 llm 存在，llm_review 配置关闭也不调用
        result = asyncio.run(agent.review({}, artifacts))
        assert result["issues"] == []

    def test_agent_type_and_config_section(self):
        agent = CodeReviewerAgent({"agents": {"code_reviewer": {"review": {"fast_mode": False}}}})
        assert agent.agent_type.value == "code_reviewer"
        # fast_mode=False 时连静态检查都不做
        artifacts = [_art("res://scripts/b.gd", "func f():\n\tpass\n")]
        result = asyncio.run(agent.review({}, artifacts))
        assert result["passed"] is True


class TestRefactorAgent:
    def test_fast_mode_default_returns_unchanged(self):
        agent = RefactorAgent({})
        artifacts = [_art("res://scripts/a.gd", "extends Node\n")]
        result = asyncio.run(agent.refactor({}, artifacts, {"needs_refactor": True}))
        assert result == artifacts

    def test_no_refactor_needed_returns_unchanged(self):
        agent = RefactorAgent({"agents": {"refactor": {"refactor": {"fast_mode": False}}}})
        artifacts = [_art("res://scripts/a.gd", "extends Node\n")]
        result = asyncio.run(agent.refactor({}, artifacts, {"needs_refactor": False}))
        assert result == artifacts

    def test_marks_refactored_when_enabled_and_needed(self):
        agent = RefactorAgent({"agents": {"refactor": {"refactor": {"fast_mode": False}}}})
        artifacts = [_art("res://scripts/a.gd", "extends Node\n")]
        result = asyncio.run(agent.refactor({}, artifacts, {"needs_refactor": True}))
        assert result[0]["metadata"]["refactored"] is True


class TestTestGeneratorAgent:
    def test_generates_stub_only_for_class_name_gd(self):
        agent = TestGeneratorAgent({})
        artifacts = [
            _art("res://scripts/player.gd", "class_name Player\nextends Node\n"),
            _art("res://scripts/util.gd", "extends Node\n"),  # 无 class_name → 跳过
            _art("res://scenes/main.tscn", "[gd_scene]\n"),   # 非 .gd → 跳过
        ]
        tests = asyncio.run(agent.generate_tests({}, artifacts))
        assert [t["file_path"] for t in tests] == ["res://scripts/player_test.gd"]
        assert "extends GutTest" in tests[0]["content"]
        assert tests[0]["metadata"]["test_for"] == "res://scripts/player.gd"

    def test_disabled_by_config(self):
        agent = TestGeneratorAgent({"agents": {"test_generator": {"test": {"enabled": False}}}})
        artifacts = [_art("res://scripts/player.gd", "class_name Player\n")]
        assert asyncio.run(agent.generate_tests({}, artifacts)) == []


class TestMainReviewerAgent:
    def test_warns_on_todo_and_missing_gdm_fields(self):
        agent = MainReviewerAgent({})
        artifacts = [_art("res://scripts/a.gd", "extends Node\n# TODO\n")]
        state = {"game_design_model": {}, "scene_description": {}}
        result = asyncio.run(agent.final_check(state, artifacts))
        assert result["passed"] is False
        assert any("TODO" in w or "未完成" in w for w in result["warnings"])
        assert any("设计缺少" in w for w in result["warnings"])
        assert any("实体" in w for w in result["warnings"])

    def test_passes_with_complete_gdm_and_entities(self):
        agent = MainReviewerAgent({})
        artifacts = [_art("res://scripts/a.gd", "extends Node\n\nfunc _ready() -> void:\n\tprint(\"hi\")\n")]
        state = {
            "game_design_model": {
                "genre": "platformer",
                "core_loop": "跑跳",
                "player_actions": ["move"],
                "win_conditions": ["到终点"],
                "fail_conditions": ["掉落"],
                "entities": [{"name": "Player"}],
            },
            "scene_description": {},
        }
        result = asyncio.run(agent.final_check(state, artifacts))
        assert result["passed"] is True
        assert result["warnings"] == []
