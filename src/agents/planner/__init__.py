"""GameForge - 规划Agent模块

负责将游戏策划文档解析为开发任务。
"""

import copy
import json
import os
from typing import Any, Dict, List, Optional
from src.agents.base import BaseAgent
from src.core.state.game_state import GameDevState, AgentType, TaskType
from src.utils.llm_client import get_llm_client

# 模板缓存
_templates_cache: Optional[List[Dict[str, Any]]] = None


def _load_templates() -> List[Dict[str, Any]]:
    global _templates_cache
    if _templates_cache is not None:
        return _templates_cache

    templates = []
    template_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "config", "templates")
    for name in ["godot_2d_platformer.json", "godot_space_shooter.json", "godot_rpg_turnbased.json"]:
        path = os.path.join(template_dir, name)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                templates.append(json.load(f))
    _templates_cache = templates
    return templates


def match_template(requirements: str) -> Optional[Dict[str, Any]]:
    """根据需求文本匹配游戏模板（打分制）

    评分规则：
    - 每个匹配的关键词 +1 分
    - 负关键词匹配 -2 分
    - 返回分数最高的模板，分数 <= 0 则不匹配
    """
    req_lower = requirements.lower()
    templates = _load_templates()

    best_tpl = None
    best_score = 0

    for tpl in templates:
        score = 0
        keywords = tpl.get("keywords", [])
        negative_keywords = tpl.get("negative_keywords", [])

        for kw in keywords:
            if kw.lower() in req_lower:
                score += 1

        for nkw in negative_keywords:
            if nkw.lower() in req_lower:
                score -= 2

        if score > best_score:
            best_score = score
            best_tpl = tpl

    return best_tpl if best_score > 0 else None


class PlannerAgent(BaseAgent):
    """规划Agent

    负责：
    - 解析游戏策划文档
    - 拆解为开发任务
    - 生成任务依赖图
    """

    def __init__(self, config: Dict[str, Any]):
        super().__init__(AgentType.PLANNER, config)
        self.llm = get_llm_client(config)

    async def execute(self, state: GameDevState, **kwargs) -> Dict[str, Any]:
        self.log_action("planner_execute")
        result = await self.plan(state)

        tasks = result.get("tasks", []) if isinstance(result, dict) else result
        if not tasks:
            self.log_error("no_task_plan_generated")
            return {"error_log": ["Failed to generate task plan"]}

        return {
            "task_plan": tasks,
            "asset_plan": result.get("asset_plan", {}) if isinstance(result, dict) else {},
            "current_phase": "planning_complete",
        }

    async def plan(self, state: GameDevState) -> Dict[str, Any]:
        requirements = state.get("project_context", {}).get("requirements", "")
        if not requirements:
            requirements = "默认游戏开发任务"

        self.log_action("generate_task_plan", {"requirements": requirements[:100]})

        # 智能品类匹配：需求文本 → 市场品类规格（代表作基款），零 LLM、确定性
        # 难度分级：easy 直接出简易成品（MVP），hard 分期生成（间接增强）
        # 未命中任何品类 → 组合引擎摇一个「基款×基款+变体牌+主题包」的概念（同一需求稳定复现）
        from src.agents.genre_fusion import build_concept_prompt_hint, roll_concept
        from src.agents.genre_specs import build_genre_prompt_hint, infer_difficulty, match_genre
        matched = match_genre(requirements)
        difficulty = infer_difficulty(requirements)
        if matched:
            genre_hint = {
                "genre": matched.id,
                "representative": matched.representative,
                "difficulty": difficulty,
            }
            hint_text = build_genre_prompt_hint(requirements, difficulty=difficulty)
            self.log_action("genre_matched", genre_hint)
        else:
            concept = roll_concept(seed=abs(hash(requirements)) % (2 ** 31))
            genre_hint = {
                "genre": concept.genre_id,
                "representative": concept.pitch,
                "difficulty": difficulty,
            }
            hint_text = build_concept_prompt_hint(concept, difficulty=difficulty)
            self.log_action("concept_rolled", {
                "pitch": concept.pitch[:80],
                "primary": concept.primary_id,
                "secondary": concept.secondary_id,
                "twist": concept.twist["name_zh"],
            })

        # 优先使用 Game Design Model 生成任务
        gdm = state.get("game_design_model")
        if gdm:
            self.log_action("using_gdm_for_planning", {"title": gdm.get("game_title", "")})
            tasks = self._plan_from_gdm(gdm)
            if tasks:
                self.log_action("task_plan_generated_from_gdm", {"task_count": len(tasks)})
                result = {"tasks": tasks, "asset_plan": self._derive_asset_plan(gdm)}
                result.update(genre_hint)
                return result

        # 次优：尝试匹配模板（确定性快速路径）
        tpl = match_template(requirements)
        if tpl:
            self.log_action("template_matched", {"template": tpl["name"]})
            # 模板在模块级缓存中共享：必须深拷贝，避免 setdefault 与后续
            # 对任务的修改直接写回缓存（同一模板多次运行会互相污染状态）。
            tasks = copy.deepcopy(tpl.get("task_plan", []))
            for t in tasks:
                t.setdefault("status", "pending")
            result = {"tasks": tasks, "asset_plan": {}}
            result.update(genre_hint)
            return result

        # 兜底：LLM生成（携带品类规格/融合概念的提示）
        engine = state.get("project_context", {}).get("engine", "godot")
        result = await self._plan_with_llm(requirements, engine, genre_hint_text=hint_text)
        result.update(genre_hint)
        return result

    def _derive_asset_plan(self, gdm: Dict[str, Any]) -> Dict[str, Any]:
        """从 GameSpec/GDM 派生初步资源规划（asset_id 留待资源规划智能体补全）"""
        style = gdm.get("asset_style", "pixel")
        roles = gdm.get("required_asset_roles", [])
        assets = [{"role": r, "asset_id": "", "fallback_asset_id": ""} for r in roles]
        return {
            "style": style,
            "assets": assets,
            "missing_assets": [],
            "warnings": ["asset_plan 由 GameSpec 派生，asset_id 需资源规划智能体对照 AssetManifest 补全"],
        }

    def _derive_asset_plan_from_requirements(self, requirements: str) -> Dict[str, Any]:
        """从需求文本派生最小资源规划占位（兜底用）"""
        roles = []
        mapping = {
            "玩家": "player", "角色": "player", "敌人": "enemy", "怪": "enemy",
            "金币": "coin", "道具": "pickup", "地面": "ground", "平台": "platform",
            "子弹": "bullet", "boss": "boss",
        }
        for kw, role in mapping.items():
            if kw in requirements and role not in roles:
                roles.append(role)
        return {
            "style": "pixel",
            "assets": [{"role": r, "asset_id": "", "fallback_asset_id": ""} for r in roles],
            "missing_assets": [],
            "warnings": ["需求派生占位，asset_id 需对照 AssetManifest 补全"],
        }

    def _plan_from_gdm(self, gdm: Dict[str, Any]) -> List[Dict[str, Any]]:
        """根据 Game Design Model 生成任务计划"""
        tasks = []
        code_modules = gdm.get("code_modules", [])
        entities = gdm.get("entities", [])
        scenes = gdm.get("scenes", [])

        # 构建实体角色映射
        entity_roles = {}
        for ent in entities:
            entity_roles[ent.get("name", "")] = ent.get("role", "environment")

        # 为每个 code_module 创建任务
        for i, module in enumerate(code_modules):
            module_name = module.get("module_name", f"Module_{i+1}")
            dependencies = module.get("dependencies", [])
            # 任务 id 是 1-based（task_001 起），_module_index 返回 0-based 下标，
            # 必须加 1；否则依赖会指向不存在的 task_000，任务永远无法就绪，
            # 编排器会误判所有任务完成而提前结束工作流。
            dep_ids = [f"task_{self._module_index(code_modules, d) + 1:03d}" for d in dependencies if self._module_index(code_modules, d) >= 0]

            # 确定任务类型
            target_objects = module.get("target_game_objects", [])
            task_type = TaskType.CODE.value
            if any(entity_roles.get(obj) == "ui" for obj in target_objects):
                task_type = TaskType.UI.value
            # ui 任务的执行者是 ui_generator（M2-02 接线前错标 code_generator，
            # 任务分派时落进占位分支假装完成）
            assigned_agent = "ui_generator" if task_type == TaskType.UI.value else "code_generator"

            tasks.append({
                "id": f"task_{i+1:03d}",
                "name": f"实现{module_name}",
                "description": module.get("responsibility", f"实现{module_name}模块"),
                "type": task_type,
                "status": "pending",
                "priority": 1 if module.get("priority") == "high" else (3 if module.get("priority") == "low" else 2),
                "dependencies": dep_ids,
                "assigned_agent": assigned_agent,
                "output_files": module.get("output_files", [f"scripts/{module_name}.gd"]),
                "target_game_objects": target_objects,
                "required_components": module.get("required_components", []),
                "related_system": module.get("related_system", ""),
                "acceptance_criteria": module.get("acceptance_criteria", f"{module_name}编译通过且功能正常"),
            })

        # 添加场景构建任务（M2-06：scene 任务归队图内分发后，每条计划都必须
        # 带一个场景任务来驱动 scene_generator——此前仅在有 scenes 字段时创建，
        # 图外并行时代无所谓，归队后缺了它场景就永远不生成）
        scene_task_deps = [f"task_{i+1:03d}" for i in range(len(code_modules))]
        scene_name = (scenes[0].get("scene_name", "GameScene") if scenes else "GameScene")
        tasks.append({
            "id": f"task_{len(code_modules)+1:03d}",
            "name": "构建游戏场景",
            "description": f"根据游戏设计模型构建 {scene_name} 场景",
            "type": TaskType.SCENE.value,
            "status": "pending",
            "priority": 2,
            "dependencies": scene_task_deps,
            "assigned_agent": "scene_generator",
            "output_files": ["scenes/scene_description.json"],
            "target_game_objects": scenes[0].get("required_objects", []) if scenes else [],
            "required_components": [],
            "related_system": "scene",
            "acceptance_criteria": "场景描述JSON完整且与代码一致",
        })

        # 添加文档任务
        tasks.append({
            "id": f"task_{len(code_modules)+2:03d}",
            "name": "生成项目文档",
            "description": "生成README、项目设置建议和配置文档",
            "type": TaskType.DOCUMENTATION.value,
            "status": "pending",
            "priority": 3,
            "dependencies": [],
            "assigned_agent": "code_generator",
            "output_files": ["README.md", "ProjectSettings_Suggestions.md"],
            "target_game_objects": [],
            "required_components": [],
            "related_system": "documentation",
            "acceptance_criteria": "文档包含游戏说明、文件列表和配置建议",
        })

        # 添加音频任务（M2-02/M4-02 接线：GDM 含音频需求时，音频资产由
        # audio_generator 生成。此前 planner 从不创建 audio 任务，音频
        # 需求只存在于 GDM 里、没有任何任务驱动它落地）
        audio_count = self._count_audio_requirements(gdm)
        if audio_count > 0:
            tasks.append({
                "id": f"task_{len(code_modules)+3:03d}",
                "name": "生成游戏音频",
                "description": f"根据游戏设计模型生成 {audio_count} 个音频资产（对话/音效/BGM/环境音）",
                "type": TaskType.AUDIO.value,
                "status": "pending",
                "priority": 3,
                "dependencies": [],
                "assigned_agent": "audio_generator",
                "output_files": ["res://assets/audio/"],
                "target_game_objects": [],
                "required_components": [],
                "related_system": "audio",
                "acceptance_criteria": "音频资产与 .import 配置齐全，UI/场景引用有效",
            })

        return tasks

    @staticmethod
    def _count_audio_requirements(gdm: Dict[str, Any]) -> int:
        """统计 GDM 中的音频需求条数（字段与 audio_generator 抽取规则对齐）。"""
        count = 0
        for key in ("dialogues", "dialogue", "sfx", "bgm", "music", "ambient"):
            value = gdm.get(key)
            if isinstance(value, dict):
                count += len(value)
            elif isinstance(value, list):
                count += len(value)
        return count

    def _module_index(self, modules: List[Dict], module_name: str) -> int:
        """查找模块在列表中的索引"""
        for i, m in enumerate(modules):
            if m.get("module_name") == module_name:
                return i
        return -1

    async def _plan_with_llm(
        self, requirements: str, engine: str, genre_hint_text: str = ""
    ) -> Dict[str, Any]:
        """使用LLM生成任务计划（兜底）"""

        system_prompt = self.get_prompt_template("planner_system")
        # 规格注入：品类规格或融合概念（含基线/难度/拓展），由 plan() 决定
        genre_hint_text = genre_hint_text or ""
        genre_block = f"\n品类规格（规划必须遵守）：\n{genre_hint_text}\n" if genre_hint_text else ""
        user_prompt = f"""请根据以下游戏需求，生成开发计划（包含资源规划与任务拆解两部分）。

游戏引擎: {engine}
需求描述:
{requirements}
{genre_block}
要求：
1. 资源规划（asset_plan）：根据需求中的实体与资源角色，从项目 AssetManifest（data/asset_manifest.json）中为每个角色选择真实存在的 asset_id；找不到时填写 fallback_asset_id。
2. 任务拆解（tasks）：生成 3-6 个开发任务；若提供了品类规格，任务必须覆盖其全部"核心机制"与"基本功能基线"，并落实至少一条"拓展方向"。
3. 每个任务必须包含 id, name, description, type, priority, dependencies, assigned_agent 字段
4. type 为 "code"/"ui"/"scene"/"config"
5. assigned_agent 为 "code_generator" 或 "scene_generator"
6. 任务之间可以有合理依赖（如 GameManager 先于 UI）
7. output_files 必须使用 Godot 路径（scripts/*.gd、scenes/*.tscn）

请严格按照系统提示中的 JSON 格式输出，包含 asset_plan 与 tasks 两个字段。"""

        try:
            result = await self.llm.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=self.llm_config.get("temperature", 0.4),
                max_tokens=self.llm_config.get("max_tokens", 4096),
            )

            if result.get("parse_error"):
                self.log_error("llm_response_parse_error", {"raw": str(result.get("raw_response", ""))[:200]})
                # 统一返回 dict（调用方会 update 品类字段，裸 list 会崩）
                return {"tasks": self._create_sample_task_plan(requirements), "asset_plan": {}}

            tasks = result.get("tasks", [])
            if not tasks:
                self.log_error("no_tasks_in_response")
                sample = self._create_sample_task_plan(requirements)
                return {"tasks": sample, "asset_plan": self._derive_asset_plan_from_requirements(requirements)}

            normalized = []
            for i, task in enumerate(tasks):
                normalized.append({
                    "id": task.get("id", f"task_{i+1:03d}"),
                    "name": task.get("name", f"Task {i+1}"),
                    "description": task.get("description", ""),
                    "type": task.get("type", TaskType.CODE.value),
                    "status": "pending",
                    "priority": self._parse_priority(task.get("priority", "medium")),
                    "dependencies": task.get("dependencies", []),
                    "assigned_agent": task.get("assigned_agent", AgentType.CODE_GENERATOR.value),
                    "output_files": task.get("output_files", []),
                    "target_game_objects": task.get("target_game_objects", task.get("scene_objects", [])),
                    "required_components": task.get("required_components", []),
                    "related_system": task.get("related_system", ""),
                    "acceptance_criteria": task.get("acceptance_criteria", ""),
                })

            asset_plan = result.get("asset_plan", {})
            self.log_action("task_plan_generated", {"task_count": len(normalized), "has_asset_plan": bool(asset_plan)})
            return {"tasks": normalized, "asset_plan": asset_plan}

        except Exception as e:
            self.log_error("planner_llm_error", {"error": str(e)})
            return {"tasks": self._create_sample_task_plan(requirements), "asset_plan": {}}

    def _parse_priority(self, priority) -> int:
        if isinstance(priority, int):
            return priority
        mapping = {"high": 1, "medium": 2, "low": 3}
        return mapping.get(str(priority).lower(), 2)

    def _create_sample_task_plan(self, requirements: str) -> List[Dict[str, Any]]:
        return [
            {
                "id": "task_001",
                "name": "创建Player控制器",
                "description": "实现玩家角色的移动、跳跃控制、碰撞检测和动画状态管理",
                "type": TaskType.CODE.value,
                "status": "pending",
                "priority": 1,
                "dependencies": [],
                "assigned_agent": AgentType.CODE_GENERATOR.value,
                "output_files": ["scripts/player.gd"],
                "scene_objects": ["Player"],
                "required_components": ["CharacterBody2D", "CollisionShape2D", "Sprite2D"],
            },
            {
                "id": "task_002",
                "name": "创建GameManager、计分和UI系统",
                "description": "实现游戏状态管理器、计分系统、UI界面（HUD、菜单、分数显示）",
                "type": TaskType.CODE.value,
                "status": "pending",
                "priority": 1,
                "dependencies": [],
                "assigned_agent": AgentType.CODE_GENERATOR.value,
                "output_files": ["scripts/game_manager.gd", "scripts/score_manager.gd"],
                "scene_objects": ["GameManager"],
                "required_components": [],
            },
            {
                "id": "task_003",
                "name": "创建敌人和道具系统",
                "description": "实现敌人AI、道具生成、收集逻辑和关卡管理",
                "type": TaskType.CODE.value,
                "status": "pending",
                "priority": 2,
                "dependencies": [],
                "assigned_agent": AgentType.CODE_GENERATOR.value,
                "output_files": ["scripts/enemy.gd", "scripts/coin.gd"],
                "scene_objects": ["Enemy1", "Coin1", "Coin2"],
                "required_components": ["CharacterBody2D", "CollisionShape2D"],
            },
        ]

    async def parse_design_document(self, document: str) -> Dict[str, Any]:
        """解析游戏策划文档，提取功能模块和依赖关系

        Args:
            document: 策划文档内容

        Returns:
            解析结果，包含features、modules、dependencies
        """
        system_prompt = """你是一个游戏策划文档分析专家。请分析策划文档并提取关键信息。

输出JSON格式：
{
    "title": "项目名称",
    "genre": "游戏类型",
    "features": [
        {
            "name": "功能名称",
            "description": "功能描述",
            "priority": "high|medium|low",
            "complexity": "简单|中等|复杂"
        }
    ],
    "modules": [
        {
            "name": "模块名称",
            "description": "模块职责",
            "dependencies": ["依赖模块1", "依赖模块2"]
        }
    ],
    "dependencies": [
        {
            "from": "模块A",
            "to": "模块B",
            "type": "requires|uses|extends"
        }
    ],
    "estimated_tasks": 6
}"""

        user_prompt = f"""请分析以下游戏策划文档：

{document[:3000]}

请提取功能模块、依赖关系，并估算需要的任务数量。以JSON格式输出。"""

        try:
            result = await self.llm.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=self.llm_config.get("temperature", 0.3),
                max_tokens=self.llm_config.get("max_tokens", 2048),
            )

            if result.get("parse_error"):
                self.log_error("parse_design_doc_error")
                return self._fallback_parse_document(document)

            return {
                "title": result.get("title", "未命名项目"),
                "genre": result.get("genre", "unknown"),
                "features": result.get("features", []),
                "modules": result.get("modules", []),
                "dependencies": result.get("dependencies", []),
                "estimated_tasks": result.get("estimated_tasks", 6),
            }

        except Exception as e:
            self.log_error("parse_design_doc_llm_error", {"error": str(e)})
            return self._fallback_parse_document(document)

    def _fallback_parse_document(self, document: str) -> Dict[str, Any]:
        """LLM调用失败时的回退解析"""
        features = []
        keywords = ["玩家", "角色", "敌人", "关卡", "道具", "UI", "菜单", "音效", "特效", "物理", "碰撞", "计分", "存档"]
        for kw in keywords:
            if kw in document:
                features.append({"name": kw, "description": f"包含{kw}相关功能", "priority": "medium", "complexity": "中等"})

        return {
            "title": "未命名项目",
            "genre": "unknown",
            "features": features or [{"name": "核心玩法", "description": "游戏核心玩法", "priority": "high", "complexity": "中等"}],
            "modules": [{"name": "Core", "description": "核心模块", "dependencies": []}],
            "dependencies": [],
            "estimated_tasks": max(len(features), 3),
        }
