"""Auto Synth Fighter — 自动阻击 + 材料合成变身 GameSpec 契约与生成器。

负责把用户的一句话 Prompt 转成结构化、可落盘、可直接驱动 Godot 4 工程的
`AutoSynthGameSpec`。DeepSeek 不可用或处于 stub 模式时，确定性回落到
「毒液锈铁地牢守卫」示范规格，保证端到端恒有完整可玩工程。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import structlog
from pydantic import BaseModel, Field

logger = structlog.get_logger()

_PROMPT_PATH = (
    Path(__file__).resolve().parents[2]
    / "config"
    / "prompts"
    / "auto_synth_gamespec.txt"
)

AttackMode = Literal["melee", "ranged", "shield"]


class SpriteRecipe(BaseModel):
    """DeepSeek 产出的结构化外观配方，供无生图 API 时的本地伪像素渲染器使用。"""

    silhouette: str = "prisoner"
    primary_hex: str = "#6a5a44"
    secondary_hex: str = "#3b3248"
    shadow_hex: str = "#191224"
    rim_hex: str = "#ff8c2b"
    accent_hex: str = "#39ff14"
    weapon: str = "sword"
    aura: str = "none"
    stage_tier: int = 1


class MaterialSpec(BaseModel):
    """怪物掉落、用于合成进化的材料。"""

    id: str
    name_zh: str
    color_hex: str = "#39ff14"
    accent_hex: str = "#b7ff7a"
    icon_shape: str = "shard"
    drop_weight: float = 1.0
    description: str = ""
    texture: str = ""


class StageSpec(BaseModel):
    """角色进化阶段形态：不同材料分支对应不同外观、攻击模式与数值。"""

    id: str
    tier: int = 1
    name_zh: str
    attack_mode: AttackMode = "melee"
    damage: float = 20.0
    attack_range: float = 95.0
    attack_cooldown: float = 0.7
    max_hp: float = 120.0
    move_speed: float = 185.0
    scale: float = 1.0
    art_prompt: str = ""
    sprite_recipe: SpriteRecipe = Field(default_factory=SpriteRecipe)
    texture: str = ""


class FusionRule(BaseModel):
    """合成配方：from_stage + materials -> to_stage。"""

    from_stage: str
    materials: List[str] = Field(default_factory=list)
    to_stage: str
    name_zh: str = ""
    description: str = ""


class EnemySpec(BaseModel):
    """敌方怪物原型。"""

    id: str
    name_zh: str
    hp: float = 45.0
    speed: float = 85.0
    damage: float = 10.0
    drop_material: str = "toxic_slime"
    art_prompt: str = ""
    sprite_recipe: SpriteRecipe = Field(default_factory=lambda: SpriteRecipe(silhouette="beast"))
    texture: str = ""


class WaveSpec(BaseModel):
    """刷怪波次配置。"""

    wave: int
    count: int = 6
    spawn_interval: float = 1.5
    enemy_ids: List[str] = Field(default_factory=list)
    hp_scale: float = 1.0


class HeroSpec(BaseModel):
    """主角基础设定。"""

    name: str = "地牢守卫"
    base_attack_mode: AttackMode = "melee"
    initial_stage_id: str = "stage_1_prisoner"
    move_speed: float = 185.0


class AutoSynthGameSpec(BaseModel):
    """完整 Auto Synth Fighter 玩法规格（落盘为 game_spec.json）。"""

    title: str = "毒液锈铁·地牢守卫"
    theme: str = "dungeon_alchemy"
    genre: str = "auto_synth"
    palette_base: str = "default"
    requirements: str = ""
    hero: HeroSpec = Field(default_factory=HeroSpec)
    materials: List[MaterialSpec] = Field(default_factory=list)
    stages: List[StageSpec] = Field(default_factory=list)
    fusion_tree: List[FusionRule] = Field(default_factory=list)
    enemies: List[EnemySpec] = Field(default_factory=list)
    waves: List[WaveSpec] = Field(default_factory=list)
    win_condition: str = "击退全部 4 波地牢怪潮"
    lose_condition: str = "主角生命值归零"
    assets: Dict[str, str] = Field(default_factory=dict)

    def stage_by_id(self, stage_id: str) -> Optional[StageSpec]:
        for st in self.stages:
            if st.id == stage_id:
                return st
        return None


def load_gamespec_prompt() -> str:
    try:
        return _PROMPT_PATH.read_text(encoding="utf-8")
    except OSError:
        return "Output strict JSON matching AutoSynthGameSpec."


def default_auto_synth_spec(requirements: str = "") -> AutoSynthGameSpec:
    """示范与兜底规格：毒液 + 锈铁 + 诅咒骸骨三线合成变身地牢守卫。"""
    req = (requirements or "").strip()
    title = "毒液锈铁·地牢守卫"
    if req:
        # 从需求首句提炼简短标题（最多 16 字）
        clean = re.sub(r"[。！？!?，,\n].*", "", req).strip()
        if 2 <= len(clean) <= 18:
            title = clean

    materials = [
        MaterialSpec(
            id="toxic_slime",
            name_zh="荧光毒液",
            color_hex="#39ff14",
            accent_hex="#b7ff7a",
            icon_shape="vial",
            drop_weight=1.2,
            description="半透明炼金毒液瓶，内部荧光绿自发光并漂浮微粒",
        ),
        MaterialSpec(
            id="rusty_iron",
            name_zh="锈铁残片",
            color_hex="#d96b27",
            accent_hex="#ffb35c",
            icon_shape="gear",
            drop_weight=1.2,
            description="带凹坑与铆钉的做旧黑铁护甲碎片，边缘呈火橙反光",
        ),
        MaterialSpec(
            id="cursed_bone",
            name_zh="诅咒骸骨",
            color_hex="#46f0ff",
            accent_hex="#c86bff",
            icon_shape="skull",
            drop_weight=0.9,
            description="渗出冷青与紫红幽光的地牢诅咒骨片",
        ),
    ]

    stages = [
        StageSpec(
            id="stage_1_prisoner",
            tier=1,
            name_zh="一阶·囚徒守卫",
            attack_mode="melee",
            damage=22.0,
            attack_range=105.0,
            attack_cooldown=0.68,
            max_hp=140.0,
            move_speed=195.0,
            scale=1.0,
            art_prompt=(
                "hunched dungeon prisoner fighter with torn tattered ochre cloak, "
                "rusted iron shackles, holding a jagged notched iron shortblade, "
                "dynamic crouching combat stance, 3/4 side view full body, "
                "sharp warm orange rim lighting against dark purple-gray skin and worn iron textures, "
                "Dead Cells art style, modern pixel art with crisp pixel edges and chunky painterly shading, "
                "isolated on solid pure black background, plenty of margin"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="prisoner",
                primary_hex="#8b6b43",
                secondary_hex="#3c3348",
                shadow_hex="#181224",
                rim_hex="#ff8c2b",
                accent_hex="#50e6ff",
                weapon="sword",
                aura="none",
                stage_tier=1,
            ),
        ),
        StageSpec(
            id="stage_2_venom",
            tier=2,
            name_zh="二阶·毒液刺客",
            attack_mode="ranged",
            damage=32.0,
            attack_range=260.0,
            attack_cooldown=0.52,
            max_hp=165.0,
            move_speed=225.0,
            scale=1.12,
            art_prompt=(
                "agile alchemical venom assassin with shredded dark emerald cloak, "
                "glowing cracked poison vials strapped on shoulder, dual dripping neon-green venom daggers, "
                "low leaping strike stance, 3/4 side view full body, "
                "intense toxic green inner glow and sharp cyan rim light against deep charcoal shadows, "
                "Dead Cells art style, modern pixel art with crisp pixel edges and chunky painterly shading, "
                "isolated on solid pure black background, plenty of margin"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="venom",
                primary_hex="#235c3b",
                secondary_hex="#2b213b",
                shadow_hex="#12101e",
                rim_hex="#39ff14",
                accent_hex="#9eff6b",
                weapon="toxic_blade",
                aura="toxic",
                stage_tier=2,
            ),
        ),
        StageSpec(
            id="stage_2_ironclad",
            tier=2,
            name_zh="二阶·锈铁重卫",
            attack_mode="shield",
            damage=40.0,
            attack_range=135.0,
            attack_cooldown=0.62,
            max_hp=240.0,
            move_speed=175.0,
            scale=1.18,
            art_prompt=(
                "heavy rusted ironclad dungeon warden wearing riveted pitted black-iron pauldrons, "
                "torn crimson-brown war cape, wielding a massive serrated iron greataxe and spiked buckler, "
                "grounded battle-ready stance, 3/4 side view full body, "
                "blazing flame-orange rim light with sharp blocky metallic specular highlights against indigo shadows, "
                "Dead Cells art style, modern pixel art with crisp pixel edges and chunky painterly shading, "
                "isolated on solid pure black background, plenty of margin"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="ironclad",
                primary_hex="#6c493c",
                secondary_hex="#434752",
                shadow_hex="#181520",
                rim_hex="#ff7b24",
                accent_hex="#ffd166",
                weapon="greataxe",
                aura="flame",
                stage_tier=2,
            ),
        ),
        StageSpec(
            id="stage_2_reaper",
            tier=2,
            name_zh="二阶·骸骨收割者",
            attack_mode="melee",
            damage=46.0,
            attack_range=155.0,
            attack_cooldown=0.58,
            max_hp=185.0,
            move_speed=215.0,
            scale=1.15,
            art_prompt=(
                "gaunt cursed bone reaper draped in frayed violet-black shroud, "
                "bleached ribcage pauldrons and glowing cyan skull visor, wielding a jagged cursed bone scythe, "
                "sweeping slash pose, 3/4 side view full body, "
                "cold cyan and magenta rim lighting against abyssal purple shadows, "
                "Dead Cells art style, modern pixel art with crisp pixel edges and chunky painterly shading, "
                "isolated on solid pure black background, plenty of margin"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="reaper",
                primary_hex="#4a3566",
                secondary_hex="#9da7b8",
                shadow_hex="#130d20",
                rim_hex="#46f0ff",
                accent_hex="#e056ff",
                weapon="scythe",
                aura="cyan",
                stage_tier=2,
            ),
        ),
        StageSpec(
            id="stage_3_plague_juggernaut",
            tier=3,
            name_zh="三阶·瘟疫铁甲巨神",
            attack_mode="shield",
            damage=68.0,
            attack_range=185.0,
            attack_cooldown=0.45,
            max_hp=340.0,
            move_speed=205.0,
            scale=1.34,
            art_prompt=(
                "colossal plague ironclad juggernaut forged from riveted dark iron plates and overflowing neon-green alchemy tanks, "
                "tattered molten-edged war mantle, wielding a giant toxic-infused rusted warhammer, "
                "dominant forward charge stance, 3/4 side view full body, "
                "dual flame-orange and toxic-green rim lights with glowing core and floating motes against charcoal shadows, "
                "Dead Cells art style, modern pixel art with crisp pixel edges and chunky painterly shading, "
                "isolated on solid pure black background, plenty of margin"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="juggernaut",
                primary_hex="#4c5c4a",
                secondary_hex="#694537",
                shadow_hex="#12101a",
                rim_hex="#39ff14",
                accent_hex="#ff8c2b",
                weapon="shield_hammer",
                aura="dual",
                stage_tier=3,
            ),
        ),
        StageSpec(
            id="stage_3_cursed_sovereign",
            tier=3,
            name_zh="三阶·诅咒炼金君主",
            attack_mode="ranged",
            damage=74.0,
            attack_range=310.0,
            attack_cooldown=0.38,
            max_hp=290.0,
            move_speed=235.0,
            scale=1.32,
            art_prompt=(
                "crowned cursed alchemical sovereign with horned bone halo, shredded royal indigo cloak, "
                "levitating cursed crystal core and radiant toxic-cyan runeblade staff, "
                "commanding casting combat pose, 3/4 side view full body, "
                "intense magenta and neon-cyan rim light against pure black and deep violet shadows, "
                "Dead Cells art style, modern pixel art with crisp pixel edges and chunky painterly shading, "
                "isolated on solid pure black background, plenty of margin"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="sovereign",
                primary_hex="#4b2a6b",
                secondary_hex="#23576b",
                shadow_hex="#10091c",
                rim_hex="#ff4df0",
                accent_hex="#46f0ff",
                weapon="staff",
                aura="violet",
                stage_tier=3,
            ),
        ),
    ]

    fusion_tree = [
        FusionRule(
            from_stage="stage_1_prisoner",
            materials=["toxic_slime"],
            to_stage="stage_2_venom",
            name_zh="注入荧光毒液 → 毒液刺客",
            description="切换远程毒液飞刃，攻速与移速大增",
        ),
        FusionRule(
            from_stage="stage_1_prisoner",
            materials=["rusty_iron"],
            to_stage="stage_2_ironclad",
            name_zh="锻造锈铁残片 → 锈铁重卫",
            description="切换重甲护盾震荡，生命与爆发大增",
        ),
        FusionRule(
            from_stage="stage_1_prisoner",
            materials=["cursed_bone"],
            to_stage="stage_2_reaper",
            name_zh="融合诅咒骸骨 → 骸骨收割者",
            description="超大范围骨镰顺劈，高额近战伤害",
        ),
        FusionRule(
            from_stage="stage_2_venom",
            materials=["rusty_iron", "toxic_slime"],
            to_stage="stage_3_plague_juggernaut",
            name_zh="锈铁 + 毒液 → 瘟疫铁甲巨神",
            description="重甲毒雾双核，范围震击清场",
        ),
        FusionRule(
            from_stage="stage_2_ironclad",
            materials=["toxic_slime", "rusty_iron"],
            to_stage="stage_3_plague_juggernaut",
            name_zh="毒液 + 锈铁 → 瘟疫铁甲巨神",
            description="重甲毒雾双核，范围震击清场",
        ),
        FusionRule(
            from_stage="stage_2_venom",
            materials=["cursed_bone", "toxic_slime"],
            to_stage="stage_3_cursed_sovereign",
            name_zh="骸骨 + 毒液 → 诅咒炼金君主",
            description="超远高频诅咒弹幕，双色光环",
        ),
        FusionRule(
            from_stage="stage_2_reaper",
            materials=["toxic_slime", "cursed_bone"],
            to_stage="stage_3_cursed_sovereign",
            name_zh="毒液 + 骸骨 → 诅咒炼金君主",
            description="超远高频诅咒弹幕，双色光环",
        ),
        FusionRule(
            from_stage="stage_2_ironclad",
            materials=["cursed_bone", "rusty_iron"],
            to_stage="stage_3_cursed_sovereign",
            name_zh="骸骨 + 锈铁 → 诅咒炼金君主",
            description="超远高频诅咒弹幕，双色光环",
        ),
        FusionRule(
            from_stage="stage_2_reaper",
            materials=["rusty_iron", "cursed_bone"],
            to_stage="stage_3_plague_juggernaut",
            name_zh="锈铁 + 骸骨 → 瘟疫铁甲巨神",
            description="重甲骨甲融合，范围重击",
        ),
    ]

    enemies = [
        EnemySpec(
            id="slime_crawler",
            name_zh="炼金毒史莱姆",
            hp=42.0,
            speed=88.0,
            damage=9.0,
            drop_material="toxic_slime",
            art_prompt=(
                "viscous translucent dungeon poison slime monster with floating bones inside, "
                "lunging forward 3/4 side view, toxic green inner glow and dark purple shadow base, "
                "Dead Cells art style, modern pixel art, isolated on solid pure black background"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="slime",
                primary_hex="#26733b",
                secondary_hex="#1c3d35",
                shadow_hex="#101a1c",
                rim_hex="#39ff14",
                accent_hex="#c2ff6b",
                weapon="claws",
                aura="toxic",
                stage_tier=1,
            ),
        ),
        EnemySpec(
            id="rust_hound",
            name_zh="锈铁狱犬",
            hp=64.0,
            speed=110.0,
            damage=13.0,
            drop_material="rusty_iron",
            art_prompt=(
                "armored rusted-iron dungeon hound with spiked collar and jagged fangs, "
                "prowling charge pose 3/4 side view, warm flame-orange rim light against charcoal iron plates, "
                "Dead Cells art style, modern pixel art, isolated on solid pure black background"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="beast",
                primary_hex="#6e3e33",
                secondary_hex="#3c3742",
                shadow_hex="#17121b",
                rim_hex="#ff7034",
                accent_hex="#ffb35c",
                weapon="claws",
                aura="flame",
                stage_tier=1,
            ),
        ),
        EnemySpec(
            id="bone_sentinel",
            name_zh="诅咒骸骨兵",
            hp=88.0,
            speed=95.0,
            damage=16.0,
            drop_material="cursed_bone",
            art_prompt=(
                "cursed dungeon skeleton sentinel with cracked shield and glowing cyan eye sockets, "
                "marching attack pose 3/4 side view, cold cyan and violet rim light against deep indigo shadows, "
                "Dead Cells art style, modern pixel art, isolated on solid pure black background"
            ),
            sprite_recipe=SpriteRecipe(
                silhouette="skeleton",
                primary_hex="#7f8fa6",
                secondary_hex="#3c2b57",
                shadow_hex="#140d21",
                rim_hex="#46f0ff",
                accent_hex="#d45cff",
                weapon="sword",
                aura="cyan",
                stage_tier=2,
            ),
        ),
    ]

    waves = [
        WaveSpec(wave=1, count=6, spawn_interval=1.45, enemy_ids=["slime_crawler", "rust_hound"], hp_scale=1.0),
        WaveSpec(wave=2, count=9, spawn_interval=1.25, enemy_ids=["slime_crawler", "rust_hound", "bone_sentinel"], hp_scale=1.25),
        WaveSpec(wave=3, count=12, spawn_interval=1.05, enemy_ids=["rust_hound", "bone_sentinel", "slime_crawler"], hp_scale=1.55),
        WaveSpec(wave=4, count=15, spawn_interval=0.9, enemy_ids=["bone_sentinel", "rust_hound"], hp_scale=1.9),
    ]

    return AutoSynthGameSpec(
        title=title,
        theme="dungeon_alchemy",
        genre="auto_synth",
        palette_base="default",
        requirements=req or "用毒液和锈铁合成的地牢守卫，自动砍怪升级",
        hero=HeroSpec(
            name="地牢守卫",
            base_attack_mode="melee",
            initial_stage_id="stage_1_prisoner",
            move_speed=195.0,
        ),
        materials=materials,
        stages=stages,
        fusion_tree=fusion_tree,
        enemies=enemies,
        waves=waves,
        win_condition="击退全部 4 波地牢怪潮",
        lose_condition="主角生命值归零",
    )


def _strip_json_fences(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    # 尝试截取最外层 JSON 对象
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return text[start : end + 1]
    return text


def _normalize_spec(spec: AutoSynthGameSpec, requirements: str) -> AutoSynthGameSpec:
    """补齐缺槽并校验引用完整性（保证至少 3 个阶段、有效材料与波次）。"""
    fallback = default_auto_synth_spec(requirements)
    spec.genre = "auto_synth"
    spec.requirements = requirements or spec.requirements

    if len(spec.materials) < 2:
        spec.materials = fallback.materials
    mat_ids = {m.id for m in spec.materials}

    if len(spec.stages) < 3:
        spec.stages = fallback.stages
        spec.hero.initial_stage_id = fallback.hero.initial_stage_id
        spec.fusion_tree = fallback.fusion_tree
    stage_ids = {s.id for s in spec.stages}
    tiers = {s.tier for s in spec.stages}
    if len(tiers) < 3:
        spec.stages = fallback.stages
        spec.hero.initial_stage_id = fallback.hero.initial_stage_id
        spec.fusion_tree = fallback.fusion_tree
        stage_ids = {s.id for s in spec.stages}

    if spec.hero.initial_stage_id not in stage_ids:
        tier1 = [s for s in spec.stages if s.tier == 1]
        spec.hero.initial_stage_id = (tier1[0] if tier1 else spec.stages[0]).id

    valid_rules = [
        r
        for r in spec.fusion_tree
        if r.from_stage in stage_ids
        and r.to_stage in stage_ids
        and r.from_stage != r.to_stage
        and r.materials
        and all(m in mat_ids for m in r.materials)
    ]
    if not valid_rules:
        # 自动生成从 tier1 -> tier2 -> tier3 的材料分支规则
        ordered_mats = [m.id for m in spec.materials]
        t1 = [s.id for s in spec.stages if s.tier == 1] or [spec.hero.initial_stage_id]
        t2 = [s.id for s in spec.stages if s.tier == 2]
        t3 = [s.id for s in spec.stages if s.tier >= 3]
        for idx, target in enumerate(t2):
            mat = ordered_mats[idx % len(ordered_mats)]
            st = spec.stage_by_id(target)
            valid_rules.append(
                FusionRule(
                    from_stage=t1[0],
                    materials=[mat],
                    to_stage=target,
                    name_zh=f"合成 {st.name_zh if st else target}",
                )
            )
        for idx, src in enumerate(t2):
            if not t3:
                break
            target = t3[idx % len(t3)]
            m1 = ordered_mats[idx % len(ordered_mats)]
            m2 = ordered_mats[(idx + 1) % len(ordered_mats)]
            st = spec.stage_by_id(target)
            valid_rules.append(
                FusionRule(
                    from_stage=src,
                    materials=[m1, m2] if m1 != m2 else [m1],
                    to_stage=target,
                    name_zh=f"高阶合成 {st.name_zh if st else target}",
                )
            )
    spec.fusion_tree = valid_rules

    if not spec.enemies:
        spec.enemies = fallback.enemies
    for idx, enemy in enumerate(spec.enemies):
        if enemy.drop_material not in mat_ids:
            enemy.drop_material = spec.materials[idx % len(spec.materials)].id

    enemy_ids = [e.id for e in spec.enemies]
    if not spec.waves:
        spec.waves = fallback.waves
    for w in spec.waves:
        w.enemy_ids = [eid for eid in w.enemy_ids if eid in enemy_ids] or enemy_ids[:2]
        w.count = max(3, int(w.count))

    return spec


def generate_auto_synth_spec(
    requirements: str,
    llm_config: Optional[Dict[str, Any]] = None,
) -> AutoSynthGameSpec:
    """用 DeepSeek 生成 AutoSynthGameSpec；不可用或 stub 时回落示范规格。"""
    req = (requirements or "").strip()
    if os.getenv("GAMEFORGE_SMART_PROMPTS", "1").strip().lower() in {"0", "false", "no"}:
        return default_auto_synth_spec(req)

    try:
        from src.utils.llm_client import get_llm_client, llm_stub_enabled

        cfg = llm_config
        if cfg is None:
            import yaml

            cfg_path = Path(__file__).resolve().parents[2] / "config" / "config.yaml"
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}

        if llm_stub_enabled(cfg):
            return default_auto_synth_spec(req)

        client = get_llm_client(cfg)
        system_prompt = load_gamespec_prompt()
        user_prompt = (
            f"请根据下面这条用户创意，设计一份完整的自动阻击+材料合成变身游戏 GameSpec JSON：\n\n"
            f"用户需求：{req or '用毒液和锈铁合成的地牢守卫，自动砍怪升级'}\n\n"
            f"注意：至少 3 个阶段（tier 1/2/3），同阶段用不同材料必须进化出不同形态分支，"
            f"每个形态的 sprite_recipe 颜色/武器/光环必须明显区分。"
        )
        reply = client.chat_sync(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=4000,
            temperature=0.4,
        )
        raw_json = _strip_json_fences(reply or "")
        data = json.loads(raw_json)
        spec = AutoSynthGameSpec.model_validate(data)
        normalized = _normalize_spec(spec, req)
        logger.info(
            "auto_synth.spec_generated",
            title=normalized.title,
            stages=len(normalized.stages),
            materials=len(normalized.materials),
            rules=len(normalized.fusion_tree),
        )
        return normalized
    except Exception as exc:  # noqa: BLE001
        logger.warning("auto_synth.spec_fallback", error=str(exc))
        return default_auto_synth_spec(req)


def is_auto_synth_request(requirements: str, genre: Optional[str] = None) -> bool:
    """判断请求是否走 Auto Synth Fighter 主路径。"""
    if (genre or "").strip().lower() == "auto_synth":
        return True
    text = (requirements or "").lower()
    keywords = (
        "自动阻击",
        "合成变身",
        "材料合成",
        "自动战斗",
        "自我行动",
        "进化合成",
        "合成形态",
        "auto_synth",
        "地牢守卫",
    )
    return any(kw in text for kw in keywords)
