"""GameForge - 调试修复 Agent（M2-03/M2-04 期二·项3 接生 + 统一反馈接口）

原 CodeGeneratorAgent.fix_code / _fix_fallback 的独立化身，并充当全工作流
唯一的"反馈接口"（M2-04）：

    workflow（4 处：gd_guard / compile / runtime_smoke / playtest）
        └─> DebuggerAgent.submit_feedback(state, error_log, source=...)

此前 workflow 直接调 code_generator.fix_code()，修复职责寄生在生成 Agent
身上，破坏分层；且 4 处调用各写各的 error_log 拼装，无法统一观测与路由。
submit_feedback 统一记录来源（source）、尝试次数与修复历史，后续按错误
类型路由到不同修复角色时只改这一个入口。

LLM 配置走 llm.models.debugger（config.yaml 已预留）。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ...core.state.game_state import AgentType, GameDevState
from ...utils.llm_client import get_llm_client
from ..base import BaseAgent
from ..response_parser import parse_code_response


class DebuggerAgent(BaseAgent):
    """调试修复 Agent — 全工作流统一的反馈接口"""

    def __init__(self, config: Dict[str, Any]):
        super().__init__(AgentType.DEBUGGER, config)
        self.llm = get_llm_client(config, provider=self.provider, model=self.model)

    async def execute(self, state: GameDevState, **kwargs) -> Dict[str, Any]:
        """BaseAgent 入口：等价于 submit_feedback（error_log 来自 kwargs 或 state）。"""
        error_log = kwargs.get("error_log")
        if error_log is None:
            error_log = state.get("error_log", [])
        return await self.submit_feedback(
            state, error_log, source=kwargs.get("source", "unspecified")
        )

    async def submit_feedback(
        self,
        state: GameDevState,
        error_log: List[str],
        source: str = "unspecified",
    ) -> Dict[str, Any]:
        """统一反馈接口：把任意来源的错误列表交给修复角色处理。

        Args:
            state: 当前游戏开发状态
            error_log: 编译/冒烟/安全闸门/试玩等来源的错误列表
            source: 错误来源标签（gd_guard / compile / runtime_smoke /
                playtest / pipeline ...），仅用于观测与后续路由

        Returns:
            {"code_generated": 更新后的文件, "fix_history": [...], "fix_attempts": N}
        """
        self.log_action("submit_feedback", {
            "source": source,
            "error_count": len(error_log or []),
        })

        if not error_log:
            return {
                "fix_history": state.get("fix_history", []),
                "fix_attempts": state.get("fix_attempts", 0),
            }

        code_generated = state.get("code_generated", {})
        code_context = ""
        for path, content in code_generated.items():
            if path.endswith(".gd"):
                code_context += f"\n### {path}\n```gdscript\n{content}\n```\n"

        error_text = "\n".join(str(e) for e in error_log)
        requirements = state.get("project_context", {}).get("requirements", "")
        gdm = state.get("game_design_model") or {}

        system_prompt = self.get_prompt_template("code_generator_system")
        user_prompt = f"""以下 Godot 4.x GDScript 代码存在错误，请修复。

## 原始用户需求（修复后必须继续满足）
{requirements}

## 游戏设计锚点
- 类型: {gdm.get('genre', '')}
- 核心循环: {gdm.get('core_loop', '')}

## 错误信息
```
{error_text}
```

## 相关代码
{code_context}

要求：
1. 修复所有列出的错误，保持其余逻辑不变。
2. 严格遵循 Godot 4.x GDScript 语法（snake_case、class_name、extends、signal、@export）。
3. 禁止使用 C# / Unity 语法。

请直接输出修复后的完整文件，格式如下：
```gdscript
# 文件: res://scripts/[Module]/[Name].gd
extends CharacterBody2D
...
```
每个文件用单独的代码块。"""

        try:
            response = await self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                model=self.model,
                temperature=self.llm_config.get("temperature", 0.2),
                max_tokens=self.llm_config.get("max_tokens", 16384),
            )

            artifacts = parse_code_response(
                response,
                task={"id": "fix", "name": "fix", "type": "code", "description": "修复编译错误"},
                engine="godot",
            )
            if not artifacts:
                self.log_error("fix_no_output", {"source": source, "response_preview": response[:200]})
                return self._fix_fallback(state, error_log, source)

            updated_code = dict(code_generated)
            for art in artifacts:
                fp = art["file_path"]
                # 修复输出可能是相对名，尝试对齐已有文件
                if fp not in updated_code:
                    matches = [k for k in updated_code if k.endswith(fp) or fp.endswith(k)]
                    if matches:
                        fp = matches[0]
                updated_code[fp] = art["content"]

            fix_record = {
                "error_type": f"{source}_error",
                "error_message": error_text[:200],
                "root_cause": "debugger submit_feedback",
                "source": source,
                "fixes_applied": [a["file_path"] for a in artifacts],
                "success": True,
            }
            return {
                "code_generated": updated_code,
                "fix_history": state.get("fix_history", []) + [fix_record],
                "fix_attempts": state.get("fix_attempts", 0) + 1,
            }

        except Exception as e:  # noqa: BLE001
            self.log_error("fix_llm_error", {"source": source, "error": str(e)})
            return self._fix_fallback(state, error_log, source)

    def _fix_fallback(
        self, state: GameDevState, error_log: List[str], source: str = "unspecified"
    ) -> Dict[str, Any]:
        """LLM 修复失败时的兜底（记录失败，不改动代码）。"""
        fix_record = {
            "error_type": "unknown",
            "error_message": " ".join(str(e) for e in error_log)[:200],
            "fix_description": "自动修复失败，需要人工介入",
            "root_cause": "debugger submit_feedback",
            "source": source,
            "success": False,
        }
        return {
            "code_generated": state.get("code_generated", {}),
            "fix_history": state.get("fix_history", []) + [fix_record],
            "fix_attempts": state.get("fix_attempts", 0) + 1,
        }
