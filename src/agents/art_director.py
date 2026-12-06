"""GameForge - 美术指导器（主题驱动的素材规划）

与 genre_fusion 同一个发散思路：不穷举素材，而是
「9 个素材槽位 × 25 个主题包（母题词）」= 225 种主题化素材组合，
由一次廉价的 LLM 调用产出整份《美术指导书》（各槽位的生图提示词），
LLM 不可用时回落到「母题组合模板」（仍然主题化，只是少了点灵气）。

产出直接喂给 asset_forge（风格约束仍由生图漏斗统一追加）。
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import structlog

logger = structlog.get_logger()

# 素材槽位 → 母题回退模板（{m1}/{m2} 取主题包母题词，{mood} 取主题名）
_FALLBACK_TEMPLATES: Dict[str, str] = {
    "background": "16:9 ruined {m1} dungeon corridor with {m2}, three depth layers, dark silhouette foreground, no characters, no text",
    "player": "hunched {m1} themed hero, torn cloak and riveted iron, full body 3/4 side view crouching combat, isolated on solid pure black background",
    "enemy": "single {m1} themed enemy creature, full body tense combat pose, 3/4 side view, isolated on solid pure black background",
    "pickup": "single collectible {m2} object, 1:1 centered 60-70% of frame, inner glow, isolated on solid pure black background",
    "ground": "side-view weathered {m1} ground tile, cracked mossy stone, readable footing edge",
    "platform": "side-view floating {m2} platform tile, rusted or weathered, readable silhouette",
    "decoration": "single {m2} dungeon prop, centered, torn or rusted details, isolated on solid pure black background",
    "npc": "single {m1} themed NPC, full body 3/4 side view idle, isolated on solid pure black background",
    "icon": "1:1 {m1} themed item icon, single object centered 60-70% of frame, isolated on solid pure black background, no text",
    "part_head": "isolated {m1} character head only, 3/4 side view, isolated on solid pure black background",
    "part_torso": "isolated {m1} character torso and arms only, no head, no legs, 3/4 side view, isolated on solid pure black background",
    "part_weapon": "single {m1} rusted or cursed handheld weapon, 30-45 degree view, centered, isolated on solid pure black background",
}

_REQUIRED_SLOTS = set(_FALLBACK_TEMPLATES.keys())

# 主题包 → 槽位名词（英语，供母题回退模板拼装；LLM 规划可用时会整体覆盖）
_THEME_NOUNS: Dict[str, Dict[str, str]] = {
    "farm": {"char": "farmer", "foe": "crow", "item": "crop", "ground": "grass", "platform": "wooden"},
    "space_night": {"char": "astronaut", "foe": "alien drone", "item": "energy cell", "ground": "metal deck", "platform": "steel"},
    "neon_city": {"char": "street hacker", "foe": "security drone", "item": "data chip", "ground": "wet asphalt", "platform": "neon sign"},
    "dungeon": {"char": "knight", "foe": "skeleton", "item": "gem", "ground": "stone brick", "platform": "stone slab"},
    "ocean": {"char": "deep diver", "foe": "shark", "item": "pearl", "ground": "sandy seabed", "platform": "coral"},
    "jungle": {"char": "explorer", "foe": "jaguar", "item": "fruit", "ground": "mossy earth", "platform": "vine log"},
    "snow": {"char": "snow explorer", "foe": "ice wolf", "item": "ice crystal", "ground": "snow", "platform": "ice slab"},
    "desert": {"char": "desert nomad", "foe": "giant scorpion", "item": "ancient relic", "ground": "sandstone", "platform": "sun-baked brick"},
    "volcano": {"char": "lava knight", "foe": "magma beast", "item": "ember", "ground": "basalt", "platform": "obsidian"},
    "steampunk": {"char": "inventor", "foe": "clockwork spider", "item": "brass gear", "ground": "riveted iron", "platform": "gear plate"},
    "medieval": {"char": "squire", "foe": "bandit", "item": "banner crest", "ground": "cobblestone", "platform": "timber"},
    "fairy_tale": {"char": "little fairy", "foe": "goblin", "item": "cupcake", "ground": "frosting meadow", "platform": "biscuit"},
    "stone_age": {"char": "tribal hunter", "foe": "raptor", "item": "dino egg", "ground": "packed dirt", "platform": "rough stone"},
    "wasteland": {"char": "scavenger", "foe": "mutant hound", "item": "scrap part", "ground": "cracked concrete", "platform": "rusted plate"},
    "sky_islands": {"char": "sky captain", "foe": "storm harpy", "item": "cloud shard", "ground": "cloudstone", "platform": "floating rock"},
    "bug_world": {"char": "ant rider", "foe": "beetle", "item": "honey drop", "ground": "leaf floor", "platform": "twig"},
    "wild_west": {"char": "cowboy", "foe": "outlaw", "item": "sheriff star", "ground": "dusty wood", "platform": "saloon plank"},
    "wuxia": {"char": "wandering swordsman", "foe": "bandit chief", "item": "jade token", "ground": "bamboo grove floor", "platform": "stone pillar"},
    "graveyard": {"char": "gravedigger", "foe": "wraith", "item": "soul lantern", "ground": "dead grass", "platform": "tombstone"},
    "campus": {"char": "student", "foe": "hall monitor", "item": "notebook", "ground": "checkered tile", "platform": "desk"},
    "ramen": {"char": "ramen chef", "foe": "hungry spirit", "item": "golden egg topping", "ground": "tatami", "platform": "counter"},
    "egypt": {"char": "pharaoh guard", "foe": "mummy", "item": "scarab", "ground": "sandstone brick", "platform": "gilded slab"},
    "racing_circuit": {"char": "racer", "foe": "rival racer", "item": "turbo boost", "ground": "asphalt track", "platform": "tire stack"},
    "bakery": {"char": "baker", "foe": "sourdough gremlin", "item": "golden bun", "ground": "bakery tile", "platform": "bread loaf"},
    "classic_arena": {"char": "pixel fighter", "foe": "pixel slime", "item": "pixel coin", "ground": "grid floor", "platform": "grid block"},
}


# 需求关键词 → 主题包（顺序即优先级，具体主题在前）。
# P0-1：SceneIR.theme 可能是游戏标题（模板路径）或与包不符的调色板名，
# 需求关键词是主题包匹配的最终兜底（太空→space_night，深海→ocean）。
_KEYWORD_THEMES = (
    (("太空", "宇宙", "星际", "飞船", "外星", "陨石", "space", "spaceship", "alien", "galaxy", "starship"), "space_night"),
    (("深海", "海洋", "海底", "水下", "潜水", "鲨鱼", "ocean", "underwater", "diver"), "ocean"),
    (("农场", "种植", "种田", "牧场", "farm", "farmer", "ranch"), "farm"),
    (("赛博", "霓虹", "黑客", "cyber", "neon", "hacker"), "neon_city"),
    (("地牢", "地下城", "迷宫", "宝箱", "dungeon"), "dungeon"),
    (("丛林", "雨林", "神庙", "藤蔓", "jungle", "temple"), "jungle"),
    (("雪原", "雪", "冰雪", "极光", "冰洞", "snow", "ice", "frozen"), "snow"),
    (("沙漠", "绿洲", "金字塔", "desert", "oasis"), "desert"),
    (("火山", "熔岩", "岩浆", "volcano", "lava", "magma"), "volcano"),
    (("蒸汽", "齿轮", "飞艇", "steampunk", "airship"), "steampunk"),
    (("中世纪", "骑士", "王国", "城堡", "medieval", "knight", "kingdom"), "medieval"),
    (("童话", "精灵", "公主", "fairy"), "fairy_tale"),
    (("石器", "原始", "恐龙", "部落", "穴居", "stone age", "dinosaur", "tribal"), "stone_age"),
    (("废土", "末日", "辐射", "荒漠废墟", "wasteland", "apocalypse"), "wasteland"),
    (("空岛", "浮空", "天空岛", "sky island", "floating island"), "sky_islands"),
    (("昆虫", "虫子", "蚂蚁", "蜜蜂", "bug", "insect", "ant"), "bug_world"),
    (("西部", "牛仔", "wild west", "cowboy"), "wild_west"),
    (("武侠", "江湖", "仙侠", "剑客", "大侠", "wuxia", "swordsman"), "wuxia"),
    (("墓地", "坟墓", "幽灵", "僵尸", "恐怖", "惊悚", "graveyard", "ghost", "zombie", "horror"), "graveyard"),
    (("校园", "学校", "学生", "教室", "campus", "school"), "campus"),
    (("拉面", "料理", "美食", "厨师", "餐厅", "ramen", "cooking", "chef"), "ramen"),
    (("埃及", "法老", "木乃伊", "egypt", "pharaoh", "mummy"), "egypt"),
    (("赛车", "竞速", "赛道", "racing", "race"), "racing_circuit"),
    (("烘焙", "面包", "蛋糕", "糕点", "bakery", "bread", "cake"), "bakery"),
    (("格斗", "竞技场", "擂台", "arena", "fighting"), "classic_arena"),
)

# 品类 → 默认主题包（主题与需求都给不出线索时的最后兜底）
_GENRE_DEFAULT_PACK: Dict[str, str] = {
    "shooter": "space_night",
    "rpg": "dungeon",
    "runner": "neon_city",
    "tower_defense": "medieval",
}


def _pack_by_id(pack_id: str) -> Optional[Dict[str, str]]:
    from src.agents.genre_fusion import THEME_PACKS

    for pack in THEME_PACKS:
        if pack["id"] == pack_id:
            return pack
    return None


def _find_pack_by_keywords(text: Optional[str]) -> Optional[Dict[str, str]]:
    """按需求文本关键词匹配主题包（首个命中优先）。"""
    if not text:
        return None
    lowered = text.lower()
    for keywords, pack_id in _KEYWORD_THEMES:
        if any(kw in lowered for kw in keywords):
            return _pack_by_id(pack_id)
    return None


def _resolve_pack(scene_ir: Any, requirements: Optional[str] = None) -> Optional[Dict[str, str]]:
    """主题包三级解析：

    1. SceneIR.theme 精确命中包 id（显式指定，最可信）
    2. 需求关键词命中（theme 常为游戏标题或歧义调色板名，关键词可纠偏）
    3. SceneIR.theme 命中 palette_base（sky_blue 等被多个包共享，歧义最低优先）
    4. 品类默认包（shooter→space_night）
    """
    theme = getattr(scene_ir, "theme", None)
    if theme:
        pack = _pack_by_id(theme)
        if pack:
            return pack
    pack = _find_pack_by_keywords(requirements)
    if pack:
        return pack
    if theme:
        from src.agents.genre_fusion import THEME_PACKS

        for p in THEME_PACKS:
            if p["palette_base"] == theme:
                return p
    genre = getattr(scene_ir, "genre", None)
    default_id = _GENRE_DEFAULT_PACK.get(genre or "")
    return _pack_by_id(default_id) if default_id else None


def _fallback_plan(scene_ir: Any, requirements: Optional[str] = None) -> Dict[str, str]:
    """母题组合模板：主题包名词/母题词填槽（零 LLM，依旧主题化）。

    槽位名词表（char/foe/item/ground...）优先，剩余槽位用母题词补位。
    """
    pack = _resolve_pack(scene_ir, requirements)
    nouns = _THEME_NOUNS.get(pack["id"], {}) if pack else {}
    motifs = (pack["motifs"].split() if pack else [])
    m1 = nouns.get("char") or (motifs[0] if motifs else "cozy village")
    m2 = nouns.get("foe") or (motifs[1] if len(motifs) > 1 else m1)
    mood = pack["name_zh"] if pack else "cozy"
    plan = {
        slot: tpl.format(m1=m1, m2=m2, mood=mood)
        for slot, tpl in _FALLBACK_TEMPLATES.items()
    }
    # 背景用场景词（母题第二个词通常是地标：谷仓/风车/神庙），不用角色词
    scene_word = (motifs[1] if len(motifs) > 1 else None) or nouns.get("ground") or m1
    plan["background"] = _FALLBACK_TEMPLATES["background"].format(m1=scene_word, m2=m2, mood=mood)
    # 槽位专名覆盖（比母题词更贴角色）
    overrides = {
        "ground": nouns.get("ground"), "platform": nouns.get("platform"),
        "enemy": nouns.get("foe"), "pickup": nouns.get("item"),
    }
    for slot, noun in overrides.items():
        if noun:
            plan[slot] = _FALLBACK_TEMPLATES[slot].format(m1=noun, m2=noun, mood=mood)
    if pack:
        logger.info("art_director.fallback_plan", theme=pack["id"], slots=len(plan))
    return plan


def resolve_palette_base(scene_ir: Any, requirements: Optional[str] = None) -> Optional[str]:
    """解析场景应使用的调色板基色（palette_base）。

    供美术资源后处理（asset_forge 的像素化量化）复用同一套主题解析逻辑，
    让 AI 贴图与程序化几何（scene_to_godot._get_palette）处于同一色彩体系。
    这也是 palette_base 此前只被程序化几何使用的补漏点。
    """
    pack = _resolve_pack(scene_ir, requirements)
    return pack.get("palette_base") if pack else None


def plan_art(scene_ir: Any, requirements: Optional[str] = None) -> Dict[str, str]:
    """规划整份美术指导书：{素材槽位: 英文生图提示}。

    requirements 为原始需求文本：当 SceneIR.theme 无法命中主题包时
    （theme 常为游戏标题），按需求关键词匹配主题包纠偏。

    LLM 一次调用产出全部槽位（含 part_head/part_torso/part_weapon），
    输出缺槽/解析失败 → 按槽回落母题组合模板，保证恒有可用方案。

    P2：槽位提示词允许包含简要画法描述（材质/光照/描边/剪影，
    并要求全槽位统一光位与描边），不再限制 "no style keywords"——
    "怎么画"此前被整体丢给全局风格串，是美术控制力缺失的主因；
    全局 Dead Cells 美术协议仍由生图漏斗统一追加（apply_art_style）。
    """
    fallback = _fallback_plan(scene_ir, requirements)
    if os.getenv("GAMEFORGE_SMART_PROMPTS", "1").strip().lower() in {"0", "false", "no"}:
        return fallback

    pack = _resolve_pack(scene_ir, requirements)
    motifs = pack["motifs"] if pack else "ruined dungeon"
    genre = getattr(scene_ir, "genre", "platformer")
    try:
        from src.image.style import load_art_bible
        from src.utils.llm_client import get_llm_client

        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        import yaml

        cfg_path = os.path.join(repo_root, "config", "config.yaml")
        llm_config = {}
        if os.path.isfile(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                llm_config = yaml.safe_load(f) or {}
        client = get_llm_client(llm_config)
        reply = client.chat_sync(
            messages=[
                {"role": "system", "content": load_art_bible()},
                {"role": "user", "content": (
                    f'Art-direct a {genre} game themed "{motifs}" under the Dead Cells bible. '
                    f"Write one English image prompt for each asset slot (max 45 words, no quotes). "
                    f"Word order MUST be: subject and gear, pose and camera, materials and rim-light contrast, "
                    f"pixel-edge style, pure black background, negatives. "
                    f"Characters: hunched or combat crouch, full body 3/4 side view, warm orange rim light, "
                    f"readable silhouette, bold outline. "
                    f"Props/icons: 1:1 centered 60-70%. Background: 16:9 three depth layers. "
                    f"Reply with STRICT JSON only: "
                    f'{{"background":"...","player":"...","enemy":"...","pickup":"...",'
                    f'"ground":"...","platform":"...","decoration":"...","npc":"...","icon":"...",'
                    f'"part_head":"...","part_torso":"...","part_weapon":"..."}}'
                )},
            ],
            max_tokens=4000,
            temperature=0.4,
        )
        import json

        text = (reply or "").strip()
        # 剥掉可能的 ```json 围栏
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        plan = json.loads(text)
        if isinstance(plan, dict):
            clean = {k: str(v).strip() for k, v in plan.items()
                     if k in _REQUIRED_SLOTS and v and len(str(v)) < 900}
            # 缺槽回落
            for slot in _REQUIRED_SLOTS:
                clean.setdefault(slot, fallback[slot])
            logger.info("art_director.llm_plan", theme=motifs, slots=len(clean))
            return clean
    except Exception as e:  # noqa: BLE001
        logger.warning("art_director.llm_plan_failed", error=str(e))
    return fallback


_STAGE_ART_PROMPT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "config",
    "prompts",
    "auto_synth_art_stages.txt",
)


def _load_stage_art_prompt() -> str:
    try:
        with open(_STAGE_ART_PROMPT_PATH, "r", encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def _build_protocol_zh(
    asset_type: str,
    subject: str,
    composition: str,
    material_light: str,
    palette: str,
    prompt_en: str,
) -> str:
    return (
        f"【资产类型】：{asset_type}\n"
        f"【主体与细节】：{subject}\n"
        f"【视角与构图】：{composition}\n"
        f"【光影与材质】：{material_light}\n"
        f"【核心配色】：{palette}\n"
        f"【负向排除】：写实照片、平滑3D渲染、矢量扁平风、Q版大头、裁切手脚、杂乱背景、UI文字水印、模糊\n"
        f"【最终可用 Prompt（英文）】：{prompt_en}"
    )


def _fallback_auto_synth_art(spec: Any) -> Dict[str, Dict[str, Any]]:
    """根据 AutoSynthGameSpec 确定性产出全部槽位的 7 段协议、英文 Prompt 与 sprite_recipe。"""
    from src.image.style import apply_art_style

    bundle: Dict[str, Dict[str, Any]] = {}
    palette_base = getattr(spec, "palette_base", "default") or "default"

    # 1. 每个合成阶段的主角形态
    for stage in getattr(spec, "stages", []) or []:
        slot = f"hero_{stage.id}"
        recipe = stage.sprite_recipe.model_dump() if hasattr(stage.sprite_recipe, "model_dump") else dict(stage.sprite_recipe)
        recipe["stage_tier"] = int(getattr(stage, "tier", 1))
        raw_prompt = (stage.art_prompt or "").strip() or (
            f"tier {stage.tier} {stage.name_zh} fighter ({recipe.get('silhouette', 'prisoner')}) "
            f"wielding {recipe.get('weapon', 'sword')}, dynamic crouching combat stance, "
            f"3/4 side view full body, sharp {recipe.get('rim_hex', '#ff8c2b')} rim light "
            f"against dark purple-gray shadows, isolated on solid pure black background"
        )
        prompt_en = apply_art_style(raw_prompt, genre="platformer", palette_base=palette_base, slot="player")
        bundle[slot] = {
            "slot_kind": "hero_stage",
            "stage_id": stage.id,
            "tier": int(stage.tier),
            "protocol_zh": _build_protocol_zh(
                asset_type=f"2D 横版动作角色精灵（阶段 {stage.tier} · {stage.name_zh}，3:4 竖版）",
                subject=f"{stage.name_zh}，剪影 {recipe.get('silhouette')}，武器 {recipe.get('weapon')}，攻击方式 {stage.attack_mode}",
                composition="2D 横版 3/4 侧视全身入画，微蹲战斗姿态，孤立于纯黑背景并留安全边距",
                material_light=f"现代伪像素厚涂，像素阶梯边缘清晰，{recipe.get('rim_hex')} 强烈边缘光 + {recipe.get('aura')} 能量氛围",
                palette=f"纯黑底、阴影 {recipe.get('shadow_hex')}、主色 {recipe.get('primary_hex')}、高光撞色 {recipe.get('rim_hex')} / {recipe.get('accent_hex')}",
                prompt_en=prompt_en,
            ),
            "prompt_en": prompt_en,
            "sprite_recipe": recipe,
        }

    # 2. 材料图标槽位
    for mat in getattr(spec, "materials", []) or []:
        slot = f"material_{mat.id}"
        raw_prompt = (
            f"single alchemical synthesis material {mat.name_zh} ({mat.icon_shape}), "
            f"{mat.description or 'cursed dungeon relic with inner glow'}, "
            f"30-45 degree view centered 65% of frame, glowing {mat.color_hex} core and {mat.accent_hex} specular edge, "
            f"isolated on solid pure black background"
        )
        prompt_en = apply_art_style(raw_prompt, genre="platformer", palette_base=palette_base, slot="pickup")
        bundle[slot] = {
            "slot_kind": "material",
            "material_id": mat.id,
            "protocol_zh": _build_protocol_zh(
                asset_type=f"1:1 合成材料图标（{mat.name_zh}）",
                subject=f"{mat.name_zh}（形态 {mat.icon_shape}）：{mat.description}",
                composition="1:1 单体居中占画面 60%～70%，30°～45° 斜角，纯黑孤立背景",
                material_light=f"伪像素厚涂质感，内部 {mat.color_hex} 自发光与 {mat.accent_hex} 锐利块状高光",
                palette=f"纯黑底、主色 {mat.color_hex}、高光 {mat.accent_hex}",
                prompt_en=prompt_en,
            ),
            "prompt_en": prompt_en,
            "sprite_recipe": {
                "silhouette": "material",
                "icon_shape": mat.icon_shape,
                "primary_hex": mat.color_hex,
                "secondary_hex": "#2a2038",
                "shadow_hex": "#120d1c",
                "rim_hex": mat.accent_hex,
                "accent_hex": mat.color_hex,
                "weapon": "none",
                "aura": "glow",
                "stage_tier": 1,
            },
        }

    # 3. 敌人槽位
    for enemy in getattr(spec, "enemies", []) or []:
        slot = f"enemy_{enemy.id}"
        recipe = enemy.sprite_recipe.model_dump() if hasattr(enemy.sprite_recipe, "model_dump") else dict(enemy.sprite_recipe)
        raw_prompt = (enemy.art_prompt or "").strip() or (
            f"dungeon enemy {enemy.name_zh} ({recipe.get('silhouette', 'beast')}), "
            f"aggressive prowling 3/4 side view full body, sharp {recipe.get('rim_hex', '#ff5a36')} rim light, "
            f"isolated on solid pure black background"
        )
        prompt_en = apply_art_style(raw_prompt, genre="platformer", palette_base=palette_base, slot="enemy")
        bundle[slot] = {
            "slot_kind": "enemy",
            "enemy_id": enemy.id,
            "protocol_zh": _build_protocol_zh(
                asset_type=f"2D 横版动作怪物精灵（{enemy.name_zh}）",
                subject=f"{enemy.name_zh}，剪影 {recipe.get('silhouette')}，掉落材料 {enemy.drop_material}",
                composition="2D 横版 3/4 侧视全身入画，攻击前扑姿态，纯黑孤立背景",
                material_light=f"伪像素厚涂，硬朗明暗交界与 {recipe.get('rim_hex')} 边缘光",
                palette=f"纯黑底、主色 {recipe.get('primary_hex')}、边缘光 {recipe.get('rim_hex')}",
                prompt_en=prompt_en,
            ),
            "prompt_en": prompt_en,
            "sprite_recipe": recipe,
        }

    # 4. 合成特效 / 背景 / 地面
    fx_prompt = apply_art_style(
        "radiant alchemical synthesis burst ring, glowing cyan toxic-green and warm flame-orange energy shards, "
        "centered 1:1 VFX sprite, isolated on solid pure black background",
        genre="platformer",
        palette_base=palette_base,
        slot="icon",
    )
    bundle["fx_synth"] = {
        "slot_kind": "fx",
        "protocol_zh": _build_protocol_zh(
            asset_type="1:1 合成变身特效精灵",
            subject="炼金合成光环与飞溅能量微粒",
            composition="1:1 居中爆发环，纯黑孤立背景",
            material_light="高饱和荧光青、毒液绿与暖橙撞色发光块面",
            palette="纯黑底、#46f0ff、#39ff14、#ff8c2b",
            prompt_en=fx_prompt,
        ),
        "prompt_en": fx_prompt,
        "sprite_recipe": {
            "silhouette": "fx_synth",
            "primary_hex": "#46f0ff",
            "secondary_hex": "#39ff14",
            "shadow_hex": "#130c22",
            "rim_hex": "#ff8c2b",
            "accent_hex": "#ffffff",
            "weapon": "none",
            "aura": "dual",
            "stage_tier": 3,
        },
    }

    bg_prompt = apply_art_style(
        f"16:9 ruined gothic {getattr(spec, 'theme', 'dungeon')} arena slice, three depth layers, "
        "dark hanging chains foreground silhouette, cracked mossy stone pillars midground, "
        "foggy gothic arches with cold cyan and warm torchlight volumetric rays in background, no characters",
        genre="platformer",
        palette_base=palette_base,
        slot="background",
    )
    bundle["background"] = {
        "slot_kind": "background",
        "protocol_zh": _build_protocol_zh(
            asset_type="16:9 2D 横版竞技场背景切片",
            subject=f"哥特地牢战场（主题 {getattr(spec, 'theme', 'dungeon')}），含前中远三层景深",
            composition="16:9 严格 2D 平视，前景铁链剪影 + 中景石柱平台 + 远景拱门体积光",
            material_light="潮湿裂纹石砖与冷青/火橙体积光束，暗部压入深紫炭黑",
            palette="深紫炭黑、暗石灰、冷青光束、暖橙火光",
            prompt_en=bg_prompt,
        ),
        "prompt_en": bg_prompt,
        "sprite_recipe": {
            "silhouette": "background",
            "primary_hex": "#1d162c",
            "secondary_hex": "#2e2442",
            "shadow_hex": "#0c0814",
            "rim_hex": "#46f0ff",
            "accent_hex": "#ff8c2b",
            "weapon": "none",
            "aura": "none",
            "stage_tier": 1,
        },
    }

    ground_prompt = apply_art_style(
        "side-view weathered cracked mossy dungeon stone floor tile, damp sheen, sharp top footing edge",
        genre="platformer",
        palette_base=palette_base,
        slot="ground",
    )
    bundle["ground"] = {
        "slot_kind": "ground",
        "protocol_zh": _build_protocol_zh(
            asset_type="横版地牢地面切片",
            subject="风化裂纹青苔石砖地面，顶部受光边缘清晰",
            composition="横版平视可无缝衔接的石砖台面",
            material_light="伪像素石材颗粒与潮湿反光，顶部冷青微光",
            palette="暗石灰、深紫缝隙、幽绿苔藓、冷青边缘",
            prompt_en=ground_prompt,
        ),
        "prompt_en": ground_prompt,
        "sprite_recipe": {
            "silhouette": "ground",
            "primary_hex": "#332c44",
            "secondary_hex": "#203b31",
            "shadow_hex": "#120e1c",
            "rim_hex": "#62e2ff",
            "accent_hex": "#46b868",
            "weapon": "none",
            "aura": "none",
            "stage_tier": 1,
        },
    }

    return bundle


def plan_auto_synth_art(
    spec: Any,
    llm_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """为 AutoSynthGameSpec 规划全部阶段/材料/敌人的 Dead Cells 美术方案。

    输出结构：{slot_id: {"protocol_zh", "prompt_en", "sprite_recipe", ...}}。
    DeepSeek 可用时用圣经 + 阶段分化协议润色；不可用或 stub 时回落确定性方案。
    """
    fallback = _fallback_auto_synth_art(spec)
    if os.getenv("GAMEFORGE_SMART_PROMPTS", "1").strip().lower() in {"0", "false", "no"}:
        return fallback

    try:
        import json
        import yaml
        from src.image.style import apply_art_style, load_art_bible
        from src.utils.llm_client import get_llm_client, llm_stub_enabled

        cfg = llm_config
        if cfg is None:
            repo_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
            cfg_path = os.path.join(repo_root, "config", "config.yaml")
            if os.path.isfile(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as handle:
                    cfg = yaml.safe_load(handle) or {}
            else:
                cfg = {}

        if llm_stub_enabled(cfg):
            return fallback

        stage_briefs = [
            {
                "slot": f"hero_{s.id}",
                "tier": s.tier,
                "name_zh": s.name_zh,
                "attack_mode": s.attack_mode,
                "recipe": s.sprite_recipe.model_dump() if hasattr(s.sprite_recipe, "model_dump") else dict(s.sprite_recipe),
            }
            for s in (getattr(spec, "stages", []) or [])
        ]
        mat_briefs = [
            {
                "slot": f"material_{m.id}",
                "name_zh": m.name_zh,
                "color_hex": m.color_hex,
                "icon_shape": m.icon_shape,
                "description": m.description,
            }
            for m in (getattr(spec, "materials", []) or [])
        ]
        enemy_briefs = [
            {
                "slot": f"enemy_{e.id}",
                "name_zh": e.name_zh,
                "drop_material": e.drop_material,
            }
            for e in (getattr(spec, "enemies", []) or [])
        ]
        fusion_briefs = [
            {"from": r.from_stage, "materials": r.materials, "to": r.to_stage}
            for r in (getattr(spec, "fusion_tree", []) or [])
        ]

        system_msg = load_art_bible() + "\n\n" + _load_stage_art_prompt()
        user_msg = (
            f"请为游戏《{getattr(spec, 'title', '地牢守卫')}》（主题：{getattr(spec, 'theme', 'dungeon')}）"
            f"生成全部阶段形态、材料与怪物的美术协议与 sprite_recipe JSON。\n"
            f"阶段列表：{json.dumps(stage_briefs, ensure_ascii=False)}\n"
            f"材料列表：{json.dumps(mat_briefs, ensure_ascii=False)}\n"
            f"合成树：{json.dumps(fusion_briefs, ensure_ascii=False)}\n"
            f"怪物列表：{json.dumps(enemy_briefs, ensure_ascii=False)}\n"
            f"务必确保不同材料分支（如毒液/锈铁/骸骨）对应的阶段形态在装备轮廓、配色、边缘光上肉眼可区分。"
            f"仅返回严格 JSON。"
        )
        client = get_llm_client(cfg)
        reply = client.chat_sync(
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            max_tokens=4000,
            temperature=0.4,
        )
        text = (reply or "").strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            palette_base = getattr(spec, "palette_base", "default") or "default"
            for slot, base_entry in fallback.items():
                cand = parsed.get(slot)
                if not isinstance(cand, dict):
                    continue
                if isinstance(cand.get("protocol_zh"), str) and cand["protocol_zh"].strip():
                    base_entry["protocol_zh"] = cand["protocol_zh"].strip()
                if isinstance(cand.get("prompt_en"), str) and cand["prompt_en"].strip():
                    style_slot = (
                        "player" if slot.startswith("hero_")
                        else "enemy" if slot.startswith("enemy_")
                        else "pickup" if slot.startswith("material_")
                        else slot
                    )
                    base_entry["prompt_en"] = apply_art_style(
                        cand["prompt_en"].strip(),
                        genre="platformer",
                        palette_base=palette_base,
                        slot=style_slot,
                    )
                if isinstance(cand.get("sprite_recipe"), dict):
                    merged_recipe = dict(base_entry["sprite_recipe"])
                    for k, v in cand["sprite_recipe"].items():
                        if v is not None and v != "":
                            merged_recipe[k] = v
                    base_entry["sprite_recipe"] = merged_recipe
            logger.info("art_director.auto_synth_plan", slots=len(fallback))
    except Exception as exc:  # noqa: BLE001
        logger.warning("art_director.auto_synth_plan_failed", error=str(exc))
    return fallback

