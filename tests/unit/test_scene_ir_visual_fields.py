"""M4-03：EntityIR 视觉意图字段（color/size/sprite/animation）单元测试。

覆盖提案 §7 的 7 条测试计划：
1. 兼容性（旧构造不传新字段）
2. 旧文件（缺新字段的 .scene_ir.json）
3. 转换消费（color/size 影响 _build_scene_object 产物）
4. sprite（透出 SceneObject.sprite）
5. 容错（乱码色名/非法 size/非法 animation 不炸，回退 role 默认）
6. 配方 roundtrip（带新字段的 scene_ir 存/取后字段保留）
7. grid 品类带视觉字段不炸

另加 scene_intent 桥接模块与 asset_forge 提示词纠偏的断言。
"""
from __future__ import annotations

import copy
import json

import pytest

from src.agents.scene_ir import (
    CameraIR,
    EntityIR,
    SceneIR,
    color_intent_to_rgba,
    normalize_animation,
    normalize_color_intent,
    size_multiplier,
)
from src.agents.scene_ir_to_desc import ir_to_scene_description
from src.engine.godot.scene_intent import (
    intent_multiplier,
    intent_to_rgb_255,
    intent_to_rgba_01,
    normalize_sprite_hint,
    role_intents,
)


# ═══════════════════════════════════════════════════════════════
# 1. 兼容性：旧构造方式原样工作
# ═══════════════════════════════════════════════════════════════

def test_entity_ir_backward_compatible_defaults():
    """旧构造 EntityIR(name=..., role=...) 不传新字段 → 四个新字段全 None。"""
    e = EntityIR(name="Slime", role="enemy")
    assert e.color is None
    assert e.size is None
    assert e.sprite is None
    assert e.animation is None
    # 派生属性在无意图时必须是恒等的
    assert e.size_multiplier == 1.0
    assert e.color_rgba is None
    assert e.has_animation is False


def test_scene_ir_from_legacy_dict():
    """旧 dict（无任何视觉字段）构造 SceneIR 正常，model_dump 不含新键之外的变化。"""
    legacy = {
        "scene_name": "GameScene",
        "genre": "platformer",
        "entities": [
            {"name": "Player", "role": "player", "count": 1, "spawn_zone": "center"},
            {"name": "Slime", "role": "enemy", "count": 2},
        ],
    }
    ir = SceneIR(**copy.deepcopy(legacy))
    assert len(ir.entities) == 2
    assert all(e.color is None and e.size is None for e in ir.entities)
    dumped = ir.model_dump()
    # 新字段以显式 None 出现（平铺、dict 透传层可识别），不影响旧消费者
    assert dumped["entities"][0]["color"] is None
    assert dumped["entities"][1]["animation"] is None


def test_real_legacy_scene_ir_json_loads():
    """仓库里真实存在的旧 .scene_ir.json（无视觉字段）能被 SceneIR 加载。"""
    legacy = {
        "project_id": "gf_muks5avdjki",
        "scene_ir": {
            "scene_name": "GameScene",
            "genre": "puzzle",
            "layout": "grid",
            "difficulty": "easy",
            "camera": {"mode": "2d_side_view", "follow_target": None, "background": "warm_beige"},
            "entities": [
                {"name": "Player", "role": "player", "count": 1,
                 "spawn_zone": "center", "script": "PlayerController"},
                {"name": "Obstacle", "role": "obstacle", "count": 3,
                 "spawn_zone": "random", "script": None},
            ],
            "theme": "未命名游戏",
        },
    }
    ir = SceneIR(**legacy["scene_ir"])
    assert ir.genre == "puzzle"
    assert len(ir.entities) == 2
    assert ir.entities[0].script == "PlayerController"


# ═══════════════════════════════════════════════════════════════
# 2. 颜色意图归一化
# ═══════════════════════════════════════════════════════════════

@pytest.mark.parametrize("raw,expected", [
    ("暗红", "dark_red"),
    ("深红", "dark_red"),
    ("red", "red"),
    ("Dark_Red", "dark_red"),
    ("crimson", "dark_red"),
    ("#8B0000", "#8b0000"),
    ("#f0a", "#ff00aa"),
    ("  蓝  ", "blue"),
])
def test_normalize_color_intent_accepts_names_and_hex(raw, expected):
    assert normalize_color_intent(raw) == expected


@pytest.mark.parametrize("raw", [
    None, "", "   ", "炫彩滥炸黑", "%%%", "#12", "#GGGGGG", "not-a-color",
])
def test_normalize_color_intent_rejects_garbage(raw):
    """宽松策略：无法解析一律 None，绝不抛错。"""
    assert normalize_color_intent(raw) is None


def test_color_intent_to_rgba_from_name_and_hex():
    assert color_intent_to_rgba("dark_red") == [0.55, 0.05, 0.05, 1.0]
    rgba = color_intent_to_rgba("#ff0000")
    assert rgba[0] == 1.0 and rgba[1] == 0.0 and rgba[2] == 0.0 and rgba[3] == 1.0
    assert color_intent_to_rgba(None) is None
    assert color_intent_to_rgba("garbage") is None


# ═══════════════════════════════════════════════════════════════
# 3. 尺寸 / 动画 归一化
# ═══════════════════════════════════════════════════════════════

@pytest.mark.parametrize("raw,expected", [
    ("small", 0.5), ("medium", 1.0), ("large", 2.0), ("huge", 3.0),
    ("LARGE", 2.0), (" large ", 2.0),
])
def test_size_multiplier_known_tiers(raw, expected):
    assert size_multiplier(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "gigantic", "1", "2.0"])
def test_size_multiplier_fallback_is_identity(raw):
    """非法/缺失 → 1.0 恒等，绝不放大或缩小。"""
    assert size_multiplier(raw) == 1.0


@pytest.mark.parametrize("raw", [None, "", "  ", "none", "None", "NONE"])
def test_normalize_animation_treats_none_as_absent(raw):
    assert normalize_animation(raw) is None


@pytest.mark.parametrize("raw", ["bob", "run", "spin", "float", "pulse", "flicker", "RUN"])
def test_normalize_animation_accepts_vocabulary(raw):
    assert normalize_animation(raw) == raw.strip().lower()


def test_normalize_animation_rejects_unknown_word():
    assert normalize_animation("explode_everything") is None


# ═══════════════════════════════════════════════════════════════
# 4. EntityIR validator 行为
# ═══════════════════════════════════════════════════════════════

def test_entity_ir_validator_falls_back_on_garbage():
    """LLM 输出乱码视觉字段时不炸，字段回退 None（宽松策略）。"""
    e = EntityIR(name="Ghost", role="enemy", color="炫彩滥炸黑",
                 size="gigantic", sprite="%%%", animation="teleport")
    assert e.color is None
    assert e.size is None
    assert e.sprite == "%%%"      # sprite 是自由文本，schema 不校验
    assert e.animation is None


def test_entity_ir_keeps_valid_intents():
    e = EntityIR(name="Ghost", role="enemy", color="暗红", size="large",
                 sprite="ghost", animation="bob")
    assert e.color == "dark_red"
    assert e.size == "large"
    assert e.sprite == "ghost"
    assert e.animation == "bob"
    assert e.size_multiplier == 2.0
    assert e.color_rgba == [0.55, 0.05, 0.05, 1.0]
    assert e.has_animation is True


# ═══════════════════════════════════════════════════════════════
# 5. 转换消费：ir_to_scene_description
# ═══════════════════════════════════════════════════════════════

def _ir_with(enemy_kwargs):
    return SceneIR(
        scene_name="GameScene",
        genre="platformer",
        layout="linear",
        camera=CameraIR(mode="2d_side_view"),
        entities=[
            EntityIR(name="Player", role="player", count=1, spawn_zone="center"),
            EntityIR(name="Slime", role="enemy", count=1, spawn_zone="center",
                     **enemy_kwargs),
        ],
        theme="forest",
    )


def _find(desc, name):
    for obj in desc["game_objects"]:
        if obj["name"] == name:
            return obj
    raise AssertionError(f"{name} not in {[o['name'] for o in desc['game_objects']]}")


def test_color_intent_overrides_role_default():
    """color="暗红" 的敌人颜色必须区别于 role 默认 enemy_red。"""
    plain = ir_to_scene_description(_ir_with({}))
    tinted = ir_to_scene_description(_ir_with({"color": "暗红"}))

    plain_color = _find(plain, "Slime")["color"]
    intent_color = _find(tinted, "Slime")["color"]
    assert intent_color == [0.55, 0.05, 0.05, 1.0]
    assert intent_color != plain_color


def test_size_intent_scales_visual_and_collision_together():
    """size="large" 必须同时放大 scale 与 BoxCollision——否则视觉与物理脱节。"""
    plain = ir_to_scene_description(_ir_with({}))
    big = ir_to_scene_description(_ir_with({"size": "large"}))

    plain_obj = _find(plain, "Slime")
    big_obj = _find(big, "Slime")

    assert big_obj["scale"] == [v * 2.0 for v in plain_obj["scale"]]

    plain_col = next(c for c in plain_obj["components"] if c["type"] == "BoxCollision")
    big_col = next(c for c in big_obj["components"] if c["type"] == "BoxCollision")
    assert big_col["properties"]["size"] == [v * 2.0 for v in plain_col["properties"]["size"]]


def test_size_intent_small_shrinks_pickup_trigger_size():
    """pickup 的碰撞体写死 [0.5,0.5]，small 档要按比例缩小而不是保持原值。"""
    ir = SceneIR(
        scene_name="GameScene", genre="platformer", layout="linear",
        camera=CameraIR(mode="2d_side_view"),
        entities=[EntityIR(name="Coin", role="pickup", count=1, size="small")],
    )
    desc = ir_to_scene_description(ir)
    coin = _find(desc, "Coin")
    col = next(c for c in coin["components"] if c["type"] == "BoxCollision")
    assert col["properties"]["size"] == [0.25, 0.25]
    assert col["properties"]["isTrigger"] == "true"


def test_sprite_intent_reaches_scene_object():
    """sprite 意图必须透出到出口字段 SceneObject.sprite（此前无人写）。"""
    desc = ir_to_scene_description(_ir_with({"sprite": "ghost"}))
    assert _find(desc, "Slime")["sprite"] == "ghost"


def test_no_sprite_intent_omits_key():
    """无意图时 sprite 不出现在产物里（exclude_none 行为不变）。"""
    desc = ir_to_scene_description(_ir_with({}))
    assert "sprite" not in _find(desc, "Slime")


def test_garbage_intents_fall_back_to_role_defaults():
    """乱码视觉值不炸，且产物与不传这些字段时一致。"""
    plain = ir_to_scene_description(_ir_with({}))
    junk = ir_to_scene_description(_ir_with({
        "color": "炫彩滥炸黑", "size": "gigantic", "animation": "teleport",
    }))
    assert _find(junk, "Slime")["color"] == _find(plain, "Slime")["color"]
    assert _find(junk, "Slime")["scale"] == _find(plain, "Slime")["scale"]


def test_animation_intent_is_ir_only():
    """本期 animation 只由 IR 携带，不落 SceneObject（无对应出口字段）。"""
    desc = ir_to_scene_description(_ir_with({"animation": "bob"}))
    assert "animation" not in _find(desc, "Slime")


# ═══════════════════════════════════════════════════════════════
# 6. scene_intent 桥接模块
# ═══════════════════════════════════════════════════════════════

def test_intent_to_rgb_255_clamps_and_converts():
    assert intent_to_rgb_255("dark_red") == [140, 13, 13]
    assert intent_to_rgb_255(None) is None
    assert intent_to_rgb_255("garbage") is None


def test_intent_to_rgba_01_matches_scene_ir_helper():
    assert intent_to_rgba_01("暗红") == [0.55, 0.05, 0.05, 1.0]
    assert intent_to_rgba_01(None) is None


def test_intent_multiplier_identity_for_missing():
    assert intent_multiplier(None) == 1.0
    assert intent_multiplier("bogus") == 1.0
    assert intent_multiplier("huge") == 3.0


def test_normalize_sprite_hint_strips_and_nones():
    assert normalize_sprite_hint("  ghost  ") == "ghost"
    assert normalize_sprite_hint("") is None
    assert normalize_sprite_hint("   ") is None
    assert normalize_sprite_hint(None) is None


def test_role_intents_omits_roles_without_intent():
    """无任何视觉意图的 role 不出现在结果里 → 调用方行为与改动前一致。"""
    entities = [
        EntityIR(name="Player", role="player"),
        EntityIR(name="Slime", role="enemy", color="暗红", size="large",
                 sprite="ghost", animation="bob"),
    ]
    intents = role_intents(entities)
    assert "player" not in intents
    assert set(intents) == {"enemy"}
    enemy = intents["enemy"]
    assert enemy["rgb"] == [140, 13, 13]
    assert enemy["rgba"] == [0.55, 0.05, 0.05, 1.0]
    assert enemy["mult"] == 2.0
    assert enemy["sprite"] == "ghost"
    assert enemy["animation"] == "bob"


def test_role_intents_takes_first_when_conflicting():
    """同 role 多实体意图不一致时取首个（.tscn 分区渲染无法表达 per-entity）。"""
    entities = [
        EntityIR(name="A", role="enemy", color="暗红"),
        EntityIR(name="B", role="enemy", color="蓝色"),
    ]
    intents = role_intents(entities)
    assert intents["enemy"]["rgb"] == [140, 13, 13]


def test_role_intents_empty_for_legacy_entities():
    """全默认实体的 scene_ir → 空 dict，渲染层零行为变化。"""
    ir = SceneIR(entities=[
        EntityIR(name="Player", role="player"),
        EntityIR(name="Ground", role="ground"),
    ])
    assert role_intents(ir.entities) == {}


# ═══════════════════════════════════════════════════════════════
# 7. grid 品类 + 配方 roundtrip
# ═══════════════════════════════════════════════════════════════

def test_grid_genre_with_visual_fields_does_not_break_desc():
    """grid 品类带视觉字段：schema 不拒绝，转换层自然忽略。"""
    ir = SceneIR(
        scene_name="GameScene", genre="snake", layout="grid",
        entities=[EntityIR(name="Snake", role="player", color="绿色", size="large")],
    )
    desc = ir_to_scene_description(ir)
    assert desc["scene_name"] == "GameScene"
    # 转换层是逐实体的，grid 品类仍会产出对象（grid 特化在 scene_to_godot 侧）
    assert len(desc["game_objects"]) >= 1


def test_recipe_roundtrip_preserves_visual_fields():
    """带新字段的 scene_ir 经 model_dump → dict → SceneIR 后字段保留。"""
    ir = SceneIR(
        scene_name="GameScene", genre="platformer",
        entities=[EntityIR(name="Slime", role="enemy", color="暗红",
                           size="large", sprite="ghost", animation="bob")],
    )
    # 配方库存/取的都是 dict（core/recipes.py:112 / :188）
    stored = json.loads(json.dumps(ir.model_dump(), ensure_ascii=False))
    restored = SceneIR(**stored)
    e = restored.entities[0]
    assert e.color == "dark_red"
    assert e.size == "large"
    assert e.sprite == "ghost"
    assert e.animation == "bob"


def test_persisted_scene_ir_json_shape_is_flat():
    """model_dump 后新字段是平铺的 4 个 key，不引入嵌套结构。"""
    ir = SceneIR(entities=[EntityIR(name="Slime", role="enemy", color="暗红")])
    dumped = ir.model_dump()
    entity = dumped["entities"][0]
    assert set(entity) >= {"name", "role", "count", "spawn_zone", "script",
                           "color", "size", "sprite", "animation"}
    assert not any(isinstance(entity[k], (dict, list)) for k in
                   ("color", "size", "sprite", "animation"))


# ═══════════════════════════════════════════════════════════════
# 8. build_scene_tscn 消费视觉意图（M4-03 第 4 步）
# ═══════════════════════════════════════════════════════════════

def _tscn_for(entities, **kwargs):
    from src.engine.godot.scene_to_godot import build_scene_tscn
    ir = SceneIR(scene_name="GameScene", genre="platformer", entities=entities)
    return build_scene_tscn(ir, width=320, height=180, **kwargs)


def test_build_scene_tscn_consumes_player_color_intent():
    """无贴图/无帧时，玩家 ColorRect 覆写 IR 声明的天蓝色（而非默认青白）。"""
    tscn = _tscn_for([EntityIR(name="Player", role="player", color="天蓝")])
    assert 'parent="Player"]' in tscn or 'parent="Player"' in tscn
    # sky_blue 归一化 → 0-255 [136,206,235] → Color(0.529, 0.812, 0.922, 1.0)
    assert "Color(0.529, 0.812, 0.922, 1.0)" in tscn
    # 默认青白不应出现
    assert "Color(0.471, 0.863, 1.000, 1.0)" not in tscn


def test_build_scene_tscn_consumes_enemy_color_and_size():
    """敌人无贴图时用 IR 色；size=large 时 ColorRect offset 从 ±14 变为 ±28。"""
    tscn = _tscn_for([EntityIR(name="Slime", role="enemy", color="暗红", size="large")])
    # dark_red → [140,13,13] → Color(0.549, 0.051, 0.051, 1.0)
    assert "Color(0.549, 0.051, 0.051, 1.0)" in tscn
    # 默认红 [220,80,80] 不应出现
    assert "Color(0.863, 0.314, 0.314, 1.0)" not in tscn
    assert 'parent="Enemy1"' in tscn
    assert "offset_left = -28" in tscn
    assert "offset_right = 28" in tscn
    assert "offset_top = -28" in tscn
    assert "offset_bottom = 28" in tscn


def test_build_scene_tscn_uses_default_when_no_intent():
    """无视觉意图的实体：色块与尺寸与改动前一致（兼容性）。"""
    tscn = _tscn_for([
        EntityIR(name="Player", role="player"),
        EntityIR(name="Slime", role="enemy"),
    ])
    assert "Color(0.471, 0.863, 1.000, 1.0)" in tscn   # 玩家默认青白
    assert "Color(0.863, 0.314, 0.314, 1.0)" in tscn   # 敌人默认红
    assert "offset_left = -16" in tscn                  # 玩家默认
    assert "offset_top = -24" in tscn
    assert "offset_left = -14" in tscn                  # 敌人默认
    assert "offset_right = 14" in tscn


def test_build_scene_tscn_size_scales_sprite_with_offset():
    """有贴图时 size 意图必须同步缩放 Sprite scale，避免色块/贴图错位。"""
    assets = {"enemy": "res://assets/gen/enemy.png"}
    tscn = _tscn_for(
        [EntityIR(name="Slime", role="enemy", size="large")],
        assets=assets,
    )
    # 有贴图 → 色块透明；尺寸仍随 mult 放大
    assert "Color(1.000, 1.000, 1.000, 0.0)" in tscn
    assert "offset_left = -28" in tscn
    # Sprite scale 从 28/512≈0.0547 → 28/512*2≈0.1094
    assert "0.1094" in tscn
    assert "Vector2(28, 28)" in tscn  # Sprite 中心同步放大


def test_build_scene_tscn_illegal_color_falls_back_to_default():
    """非法色名不炸，回退 role 默认色。"""
    tscn = _tscn_for([EntityIR(name="Slime", role="enemy", color="炫彩滥炸黑")])
    assert "Color(0.863, 0.314, 0.314, 1.0)" in tscn


def test_build_scene_tscn_grid_genre_ignores_visual_fields():
    """grid 品类带视觉字段：实体不进场景树，意图不落到色块，.tscn 不炸。

    注意：grid 品类仍可能因 `player_count` 兜底生成一个 Player 节点（既有行为），
    但不得因 IR 视觉意图被染色/放大。
    """
    from src.engine.godot.scene_to_godot import build_scene_tscn
    ir = SceneIR(
        scene_name="GameScene", genre="snake",
        entities=[
            EntityIR(name="Snake", role="player", color="绿", size="large"),
            EntityIR(name="S", role="enemy", color="红", size="large"),
        ],
    )
    tscn = build_scene_tscn(ir, width=320, height=180)
    assert "Enemy1" not in tscn
    assert "GridGame" in tscn
    # 视觉意图被忽略：不出现绿/红角色色，尺寸保持默认 ±16
    assert "Color(0.200, 0.800, 0.300, 1.0)" not in tscn  # green
    assert "Color(0.900, 0.100, 0.100, 1.0)" not in tscn  # red
    if "PlayerVisual" in tscn:
        assert "offset_left = -16" in tscn  # large 未生效


def test_build_scene_tscn_animation_intent_is_ir_only_in_tscn():
    """animation 本期仅 IR 携带：.tscn 侧不因 animation 字段新增 AnimatedSprite2D。"""
    tscn = _tscn_for([
        EntityIR(name="Player", role="player", animation="bob"),
        EntityIR(name="Slime", role="enemy", animation="bob"),
    ])
    assert "AnimatedSprite2D" not in tscn
