"""GameForge - 代码审查 Agent（M2-03 期二·项3 从 code_generator 接生）

原 CodeGeneratorAgent._review / _llm_review 的独立化身：
- fast_mode（默认）: 静态检查 TODO / pass / 命名规范
- llm_review（可选）: LLM 深度审查

独立成 Agent 后获得：独立配置段（agents.code_reviewer）、独立 LLM 模型
（llm.models.code_reviewer）、独立故障隔离（审查失败不再拖垮生成主链路）、
独立可观测性（日志 agent=code_reviewer）。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ...core.state.game_state import AgentType, GameDevState
from ...utils.llm_client import get_llm_client
from ..base import BaseAgent


class CodeReviewerAgent(BaseAgent):
    """代码审查 Agent（Pipeline Phase 2）"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(AgentType.CODE_REVIEWER, config)
        self.llm = get_llm_client(config, provider=self.provider, model=self.model)

    async def execute(self, state: GameDevState, **kwargs) -> Dict[str, Any]:
        """BaseAgent 入口：审查 state.code_artifacts（无 artifacts 时直接放过）。"""
        artifacts = kwargs.get("code_artifacts") or state.get("code_artifacts") or []
        return await self.review(state, artifacts)

    async def review(
        self, state: GameDevState, code_artifacts: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """审查代码产物，返回与折叠版 _review 同构的结果。"""
        self.log_action("code_review", {"artifact_count": len(code_artifacts)})

        review_cfg = self.agent_config.get("review", {})
        fast_mode = review_cfg.get("fast_mode", True)
        llm_review = review_cfg.get("llm_review", False)

        issues: List[Dict[str, Any]] = []
        suggestions: List[str] = []

        # 快速静态检查
        if fast_mode:
            for art in code_artifacts:
                content = art.get("content", "")
                fpath = art.get("file_path", "")
                if "TODO" in content or "pass\n" in content:
                    issues.append({
                        "type": "style",
                        "severity": "low",
                        "file": fpath,
                        "message": "代码包含未完成标记 TODO 或空实现 pass",
                    })
                if fpath.endswith(".gd") and not content.startswith("extends ") and "class_name" not in content:
                    issues.append({
                        "type": "logic",
                        "severity": "medium",
                        "file": fpath,
                        "message": "GDScript 缺少 extends 或 class_name",
                    })

        # LLM 深度审查
        if llm_review and self.llm:
            try:
                llm_issues = await self._llm_review(code_artifacts)
                issues.extend(llm_issues)
            except Exception as e:  # noqa: BLE001
                self.log_error("review_llm_failed", {"error": str(e)})

        passed = not any(i.get("severity") in ("high", "medium") for i in issues)
        needs_refactor = any(i.get("severity") in ("high", "medium") for i in issues)
        return {
            "passed": passed,
            "score": 100 - len(issues) * 5,
            "issues": issues,
            "suggestions": suggestions,
            "needs_refactor": needs_refactor,
            "blocking_issues": [i for i in issues if i.get("severity") == "high"],
        }

    async def _llm_review(self, code_artifacts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """调用 LLM 进行代码审查，返回 issues 列表。"""
        system_prompt = self.get_prompt_template("reviewer_system")
        if not system_prompt:
            return []

        code_context = ""
        for art in code_artifacts:
            code_context += f"\n### {art['file_path']}\n```\n{art['content'][:2000]}\n```\n"

        user_prompt = f"""请审查以下 Godot GDScript 代码，输出 JSON 数组：
[
  {{"type": "logic|performance|style", "severity": "high|medium|low", "file": "路径", "message": "问题"}}
]

{code_context}"""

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
                return result.get("issues", [])
        except Exception as e:  # noqa: BLE001
            self.log_error("llm_review_failed", {"error": str(e)})
        return []
