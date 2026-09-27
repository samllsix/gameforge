"""GameForge - 测试生成 Agent（M2-03 期二·项3 从 code_generator 接生）

原 CodeGeneratorAgent._generate_tests 的独立化身：
- 只对 .gd 文件生成对应 GUT 测试文件
- Godot 未运行时只生成不执行

独立成 Agent 后获得独立配置段（agents.test_generator）与独立模型
（llm.models.test_generator）。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from ...core.state.game_state import AgentType, GameDevState
from ..base import BaseAgent


class TestGeneratorAgent(BaseAgent):
    """GUT 测试桩生成 Agent（Pipeline Phase 4）"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(AgentType.TEST_GENERATOR, config)

    async def execute(self, state: GameDevState, **kwargs) -> Dict[str, Any]:
        """BaseAgent 入口：为 state.code_artifacts 生成测试桩。"""
        artifacts = kwargs.get("code_artifacts") or state.get("code_artifacts") or []
        test_artifacts = await self.generate_tests(state, artifacts)
        return {"code_artifacts": test_artifacts}

    async def generate_tests(
        self, state: GameDevState, code_artifacts: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """生成 GUT 测试桩（与折叠版 _generate_tests 行为一致）。"""
        test_cfg = self.agent_config.get("test", {})
        if not test_cfg.get("enabled", True):
            return []

        test_artifacts = []
        for art in code_artifacts:
            fpath = art.get("file_path", "")
            if not fpath.endswith(".gd"):
                continue
            test_path = f"{fpath[:-3]}_test.gd"
            content = art.get("content", "")
            class_name = None
            m = re.search(r'^class_name\s+(\w+)', content, re.MULTILINE)
            if m:
                class_name = m.group(1)
            if not class_name:
                continue

            test_content = f'''## 自动生成的 GUT 测试桩
extends GutTest

func test_{class_name.lower()}_exists() -> void:
    var script = preload("res://{fpath.replace('res://', '')}")
    assert_true(script is GDScript, "{class_name} 应为 GDScript")

func test_{class_name.lower()}_has_methods() -> void:
    var script = preload("res://{fpath.replace('res://', '')}")
    # TODO: 根据实际 public_methods 补充断言
    assert_true(true, "占位测试")
'''
            test_artifacts.append({
                "file_path": test_path,
                "content": test_content,
                "language": "gdscript",
                "engine": "godot",
                "metadata": {
                    "source_task": "test_generator",
                    "test_for": fpath,
                },
            })
        return test_artifacts
