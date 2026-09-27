"""GameForge - 重构 Agent（M2-03 期二·项3 从 code_generator 接生）

原 CodeGeneratorAgent._refactor 的独立化身：
- 仅重构 review 发现的高/中优先级问题
- fast_mode 下不执行（当前为轻量重构：标记 refactored，规则可扩展）

独立成 Agent 后获得独立配置段（agents.refactor）与故障隔离。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ...core.state.game_state import AgentType, GameDevState
from ..base import BaseAgent


class RefactorAgent(BaseAgent):
    """轻量重构 Agent（Pipeline Phase 3）"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(AgentType.REFACTOR, config)

    async def execute(self, state: GameDevState, **kwargs) -> Dict[str, Any]:
        """BaseAgent 入口：重构 state.code_artifacts。"""
        artifacts = kwargs.get("code_artifacts") or state.get("code_artifacts") or []
        review_result = kwargs.get("review_result") or state.get("review_result") or {}
        refactored = await self.refactor(state, artifacts, review_result)
        return {"code_artifacts": refactored}

    async def refactor(
        self,
        state: GameDevState,
        code_artifacts: List[Dict[str, Any]],
        review_result: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """轻量重构（与折叠版 _refactor 行为一致）。"""
        refactor_cfg = self.agent_config.get("refactor", {})
        if refactor_cfg.get("fast_mode", True):
            return code_artifacts
        if not review_result.get("needs_refactor"):
            return code_artifacts

        self.log_action(
            "refactor",
            {"artifact_count": len(code_artifacts), "needs_refactor": True},
        )

        refactored = []
        for art in code_artifacts:
            # 简化重构：只做静态替换示例（如重命名、提取常量）
            # 复杂重构可接入 LLM，但保持成本可控
            content = art.get("content", "")
            # 此处可扩展具体重构规则
            refactored.append({
                "file_path": art["file_path"],
                "content": content,
                "language": art.get("language", "gdscript"),
                "engine": art.get("engine", "godot"),
                "metadata": {**art.get("metadata", {}), "refactored": True},
            })
        return refactored
