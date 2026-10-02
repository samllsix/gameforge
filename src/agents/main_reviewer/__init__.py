"""GameForge - 主审查 Agent（M2-03 期二·项3 从 code_generator 接生）

原 CodeGeneratorAgent._final_check / _llm_final_review 的独立化身：
- 确定性检查：TODO 扫描、scene_description 完整性、GDM 核心字段
- LLM 深度检查（可选）：config final_check.llm_review = true 时触发

独立成 Agent 后获得独立配置段（agents.main_reviewer）与独立模型
（llm.models.main_reviewer）。
"""
from __future__ import annotations

import json
from typing import Any, Dict

from ...core.state.game_state import AgentType, GameDevState
from ...utils.llm_client import get_llm_client
from ..base import BaseAgent


class MainReviewerAgent(BaseAgent):
    """最终门禁 Agent（Pipeline Phase 6）"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(AgentType.MAIN_REVIEWER, config)
        self.llm = get_llm_client(config, provider=self.provider, model=self.model)

    async def execute(self, state: GameDevState, **kwargs) -> Dict[str, Any]:
        """BaseAgent 入口：对 state.code_artifacts 做最终门禁。"""
        artifacts = kwargs.get("code_artifacts") or state.get("code_artifacts") or []
        return await self.final_check(state, artifacts)

    async def final_check(
        self, state: GameDevState, code_artifacts: list
    ) -> Dict[str, Any]:
        """最终门禁（与折叠版 _final_check 行为一致）。"""
        self.log_action("final_check", {"artifact_count": len(code_artifacts)})

        warnings = []
        code = {art["file_path"]: art["content"] for art in code_artifacts}

        # 确定性检查
        for fpath, content in code.items():
            if "TODO" in content or "pass\n" in content:
                warnings.append(f"{fpath} 仍包含未完成实现标记")

        gdm = state.get("game_design_model") or {}
        scene = state.get("scene_description") or {}
        required_gdm = ["genre", "core_loop", "player_actions", "win_conditions", "fail_conditions"]
        for key in required_gdm:
            if not gdm.get(key):
                warnings.append(f"设计缺少 {key}")

        entities = gdm.get("entities", []) or scene.get("game_objects", [])
        if not entities:
            warnings.append("场景没有人物、敌人、道具或环境实体")

        # 可选 LLM 审查
        llm_review_result = {}
        final_check_cfg = self.agent_config.get("final_check", {})
        if final_check_cfg.get("llm_review", False) and self.llm:
            try:
                llm_review_result = await self._llm_final_review(state, code_artifacts)
                if llm_review_result.get("blocking_issues"):
                    warnings.extend(llm_review_result["blocking_issues"])
            except Exception as e:  # noqa: BLE001
                self.log_error("final_llm_review_failed", {"error": str(e)})

        passed = not warnings
        return {
            "passed": passed,
            "warnings": warnings,
            "llm_review": llm_review_result,
        }

    async def _llm_final_review(
        self, state: GameDevState, code_artifacts: list
    ) -> Dict[str, Any]:
        """可选的 LLM 最终审查。"""
        system_prompt = self.get_prompt_template("main_reviewer_system")
        if not system_prompt:
            return {}

        code_context = "\n\n".join(
            f"### {a['file_path']}\n```\n{a['content'][:2000]}\n```"
            for a in code_artifacts
            if a['file_path'].endswith(('.gd', '.tscn', '.tres'))
        )
        gdm = state.get("game_design_model") or {}
        scene = state.get("scene_description") or {}
        user_prompt = (
            "请依据主审查规范审查以下 Godot 工程。\n\n"
            f"## 游戏设计模型（GameSpec）\n{json.dumps(gdm, ensure_ascii=False, indent=2)[:1500]}\n\n"
            f"## 场景描述（Scene IR）\n{json.dumps(scene, ensure_ascii=False, indent=2)[:1500]}\n\n"
            f"## 生成产物\n{code_context[:8000]}\n\n只输出符合规范的 JSON。"
        )
        try:
            result = await self.llm.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                model=self.model,
                temperature=self.llm_config.get("temperature", 0.2),
                max_tokens=self.llm_config.get("max_tokens", 4096),
            )
            if isinstance(result, dict) and not result.get("parse_error"):
                return result
        except Exception as e:  # noqa: BLE001
            self.log_error("llm_final_review_error", {"error": str(e)})
        return {}
