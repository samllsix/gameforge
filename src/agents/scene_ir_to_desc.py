"""Scene IR → scene_description.json 确定性转换。

根据 genre、layout、camera mode 规则性地生成完整的 Unity 场景描述，
包括坐标计算、组件绑定、颜色选择、灯光设置。
"""

import math
from typing import Any, Dict, List, Optional, Tuple

from src.agents.scene_ir import SceneIR, EntityIR, SceneDescription, SceneObject, ComponentSpec, CameraSpec, LightingSpec


# ═══════════════════════════════════════════════════════════════
#  主入口
# ═══════════════════════════════════════════════════════════════

def ir_to_scene_description(
    ir: SceneIR,
    file_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """将 SceneIR 确定性转换为 scene_description JSON dict。

    Args:
        ir: 场景中间表示
        file_metadata: 代码文件元数据（class_name → required_components 等）

    Returns:
        符合 scene_description.json 格式的 dict
    """
    file_metadata = file_metadata or {}
    palette = _get_palette(ir.theme, ir.genre)
    objects: List[SceneObject] = []

    # 全局实体索引，用于坐标计算
    entity_index = 0
    total_entities = sum(e.count for e in ir.entities)

    for entity in ir.entities:
        positions = _compute_positions(
            entity, entity_index, total_entities, ir.layout, ir.camera.mode,
            genre=getattr(ir, "genre", "") or "",
        )
        for i in range(entity.count):
            pos = positions[i] if i < len(positions) else positions[-1]
            obj = _build_scene_object(
                entity, i, pos, palette, file_metadata, ir.camera.mode,
            )
            objects.append(obj)
            entity_index += 1

    # 相机
    cam = _build_camera(ir.camera, ir.genre)

    # 灯光
    lighting = _build_lighting(ir.genre)

    scene_desc = SceneDescription(
        scene_name=ir.scene_name,
        new_scene=True,
        camera=cam,
        lighting=lighting,
        game_objects=objects,
    )
    return scene_desc.model_dump(exclude_none=True)


# ═══════════════════════════════════════════════════════════════
#  坐标计算
# ═══════════════════════════════════════════════════════════════

def _compute_positions(
    entity: EntityIR,
    global_index: int,
    total: int,
    layout: str,
    camera_mode: str,
    genre: str = "",
) -> List[Tuple[float, float, float]]:
    """根据 layout 和 spawn_zone 计算每个实例的世界坐标。

    M4-05：坐标参数化——同品类/同实体名在不同 run 会得到可复现但不同的
    布局（由 genre+name+index 哈希驱动），避免「每次生成都一模一样」。
    """
    is_2d = "2d" in camera_mode or "side" in camera_mode
    positions = []
    rng = _layout_rng(genre, entity.name, global_index, layout)

    for i in range(entity.count):
        idx = global_index + i

        if layout == "linear":
            x = (idx - total / 2) * 3.0
            y = _zone_y(entity.spawn_zone, is_2d)
            z = 0 if is_2d else 0
        elif layout == "arena":
            angle = (2 * math.pi * idx) / max(total, 1)
            radius = 5.0
            x = math.cos(angle) * radius
            y = math.sin(angle) * radius if not is_2d else _zone_y(entity.spawn_zone, is_2d)
            z = math.sin(angle) * radius if is_2d else 0
        elif layout == "grid":
            cols = max(1, int(math.ceil(math.sqrt(total))))
            row = idx // cols
            col = idx % cols
            x = (col - cols / 2) * 3.0
            y = _zone_y(entity.spawn_zone, is_2d)
            z = row * 3.0 if not is_2d else 0
        else:  # room_based / open_world
            x = _zone_x(entity.spawn_zone) + i * 2.0
            y = _zone_y(entity.spawn_zone, is_2d)
            z = 0 if is_2d else i * 2.0

        # M4-05：在网格/线性布局上叠加确定性抖动（ground 等大块保持稳定）
        if entity.role not in ("ground", "boundary", "manager") and total > 1:
            jitter = 0.35
            x += rng.uniform(-jitter, jitter)
            if is_2d and entity.role not in ("player",):
                y += rng.uniform(-0.15, 0.25)
            elif not is_2d:
                z += rng.uniform(-jitter, jitter)

        positions.append((round(x, 2), round(y, 2), round(z, 2)))

    return positions


def _layout_rng(genre: str, name: str, index: int, layout: str):
    """确定性 RNG：同 (genre, name, index, layout) 跨 run 稳定，不同实体不撞。"""
    import hashlib
    import random

    key = f"{genre}|{name}|{index}|{layout}".encode("utf-8")
    seed = int(hashlib.md5(key).hexdigest()[:8], 16)
    return random.Random(seed)


def _zone_x(zone: str) -> float:
    return {"left": -6, "right": 6, "center": 0, "top": 0, "bottom": 0, "random": 0}.get(zone, 0)


def _zone_y(zone: str, is_2d: bool) -> float:
    if is_2d:
        return {"bottom": -3, "top": 3, "center": 0, "left": 0, "right": 0, "random": 1}.get(zone, 0)
    return 0


# ═══════════════════════════════════════════════════════════════
#  场景对象构建
# ═══════════════════════════════════════════════════════════════

_ROLE_TO_TYPE: Dict[str, str] = {
    "player": "CharacterBody2D",
    "ground": "StaticBody2D",
    "platform": "StaticBody2D",
    "obstacle": "StaticBody2D",
    "enemy": "CharacterBody2D",
    "npc": "CharacterBody2D",
    "pickup": "Area2D",
    "spawner": "Node2D",
    "manager": "Node",
    "decoration": "Node2D",
    "boundary": "StaticBody2D",
    "camera": "Camera2D",
    "wall": "StaticBody2D",
    "trigger": "Area2D",
    "spawn_point": "Node2D",
    "light": "PointLight2D",
}

_ROLE_TO_SCALE: Dict[str, List[float]] = {
    "player": [1, 1, 1],
    "ground": [20, 0.5, 1],
    "platform": [4, 0.5, 1],
    "obstacle": [1, 1, 1],
    "enemy": [1, 1, 1],
    "npc": [1, 1, 1],
    "pickup": [0.5, 0.5, 0.5],
    "spawner": [1, 1, 1],
    "manager": [1, 1, 1],
    "decoration": [1, 2, 1],
    "boundary": [1, 1, 1],
    "camera": [1, 1, 1],
}

_ROLE_TO_COMPONENTS: Dict[str, List[str]] = {
    "player": ["BoxCollision"],
    "ground": ["BoxCollision"],
    "platform": ["BoxCollision"],
    "obstacle": ["BoxCollision"],
    "enemy": ["BoxCollision"],
    "npc": ["BoxCollision"],
    "pickup": ["BoxCollision"],
    "spawner": [],
    "manager": [],
    "decoration": [],
    "boundary": ["BoxCollision"],
    "camera": [],
}

_ROLE_TO_TAG: Dict[str, str] = {
    "player": "Player",
    "enemy": "Untagged",
    "pickup": "Untagged",
}

_ROLE_TO_COLOR: Dict[str, str] = {
    "player": "player_blue",
    "ground": "ground_brown",
    "platform": "platform_gray",
    "obstacle": "obstacle_red",
    "enemy": "enemy_red",
    "npc": "npc_green",
    "pickup": "coin_gold",
    "decoration": "tree_green",
}


def _build_scene_object(
    entity: EntityIR,
    instance_idx: int,
    position: Tuple[float, float, float],
    palette: Dict[str, List[float]],
    file_metadata: Dict[str, Any],
    camera_mode: str,
) -> SceneObject:
    name = entity.name if entity.count == 1 else f"{entity.name}{instance_idx + 1}"
    obj_type = _ROLE_TO_TYPE.get(entity.role, "Node2D")

    # ── M4-03：尺寸意图 ──
    # 倍率必须同时作用于 scale 与碰撞体，否则视觉与物理脱节
    # （只看 scale 会得到"看起来变大但撞不到"的实体）。
    mult = entity.size_multiplier
    scale = [v * mult for v in _ROLE_TO_SCALE.get(entity.role, [1, 1, 1])]

    if entity.role == "ground" and "2d" in camera_mode:
        scale = [20 * mult, 0.5 * mult, 1]

    components: List[ComponentSpec] = []
    for comp_type in _ROLE_TO_COMPONENTS.get(entity.role, []):
        props: Dict[str, str] = {}
        if comp_type == "BoxCollision":
            if entity.role == "ground":
                props = {"size": [20 * mult, 1 * mult]}
            elif entity.role == "pickup":
                props = {"size": [0.5 * mult, 0.5 * mult], "isTrigger": "true"}
            elif entity.role == "platform":
                props = {"size": [4 * mult, 0.5 * mult]}
            else:
                props = {"size": [1 * mult, 1 * mult]}
        components.append(ComponentSpec(type=comp_type, properties=props))

    # 自定义脚本
    if entity.script:
        components.append(ComponentSpec(type=entity.script, properties={}))

    # 颜色：M4-03 视觉意图优先，无法解析时回退 role 默认色
    color_key = _ROLE_TO_COLOR.get(entity.role)
    color = list(palette.get(color_key, palette.get("default", [1, 1, 1, 1])))
    intent_rgba = entity.color_rgba
    if intent_rgba is not None:
        color = intent_rgba

    # Tag
    tag = _ROLE_TO_TAG.get(entity.role, "")

    # M4-03：贴图意图。出口字段 SceneObject.sprite 早已存在但此前无人写；
    # 注意这只是「意图」透出，真正生效靠 asset_forge 的槽位/keyword 纠偏
    # （scene_to_godot 的纹理来自 assets dict 的固定槽位键，不读这个字符串）。
    sprite = (str(entity.sprite).strip() or None) if entity.sprite else None

    return SceneObject(
        name=name,
        type=obj_type,
        role=entity.role,
        position=list(position),
        rotation=[0, 0, 0],
        scale=scale,
        tag=tag,
        layer=0,
        is_static=entity.role in ("ground", "platform", "decoration", "boundary"),
        color=color,
        sprite=sprite,
        components=components,
    )


# ═══════════════════════════════════════════════════════════════
#  相机 / 灯光
# ═══════════════════════════════════════════════════════════════

def _build_camera(cam_ir, genre: str) -> CameraSpec:
    bg = _BACKGROUND_COLORS.get(cam_ir.background, [0.5, 0.8, 1.0, 1.0])
    if cam_ir.mode in ("2d_side_view", "top_down"):
        pos = [0, 0, -10] if cam_ir.mode == "2d_side_view" else [0, 10, 0]
        return CameraSpec(
            position=pos,
            orthographic=True,
            orthographic_size=6.0,
            background_color=bg,
        )
    return CameraSpec(
        position=[0, 2, -8],
        orthographic=False,
        orthographic_size=6.0,
        background_color=bg,
    )


def _build_lighting(genre: str) -> LightingSpec:
    return LightingSpec(type="directional", intensity=1.0, rotation=[50, -30, 0])


# ═══════════════════════════════════════════════════════════════
#  调色板
# ═══════════════════════════════════════════════════════════════

_PALETTES: Dict[str, Dict[str, List[float]]] = {
    "default": {
        "player_blue": [0.2, 0.5, 1.0, 1.0],
        "ground_brown": [0.4, 0.26, 0.13, 1.0],
        "platform_gray": [0.6, 0.6, 0.6, 1.0],
        "obstacle_red": [0.8, 0.2, 0.2, 1.0],
        "enemy_red": [0.9, 0.1, 0.1, 1.0],
        "npc_green": [0.2, 0.8, 0.3, 1.0],
        "coin_gold": [1.0, 0.84, 0.0, 1.0],
        "tree_green": [0.13, 0.55, 0.13, 1.0],
        "default": [0.7, 0.7, 0.7, 1.0],
    },
    "space": {
        "player_blue": [0.3, 0.7, 1.0, 1.0],
        "ground_brown": [0.2, 0.2, 0.3, 1.0],
        "platform_gray": [0.4, 0.4, 0.5, 1.0],
        "obstacle_red": [1.0, 0.3, 0.3, 1.0],
        "enemy_red": [1.0, 0.0, 0.0, 1.0],
        "npc_green": [0.0, 1.0, 0.5, 1.0],
        "coin_gold": [1.0, 1.0, 0.5, 1.0],
        "tree_green": [0.0, 0.8, 0.8, 1.0],
        "default": [0.5, 0.5, 0.6, 1.0],
    },
    "forest": {
        "player_blue": [0.2, 0.4, 0.9, 1.0],
        "ground_brown": [0.36, 0.25, 0.15, 1.0],
        "platform_gray": [0.5, 0.5, 0.4, 1.0],
        "obstacle_red": [0.7, 0.3, 0.2, 1.0],
        "enemy_red": [0.8, 0.15, 0.1, 1.0],
        "npc_green": [0.3, 0.7, 0.2, 1.0],
        "coin_gold": [1.0, 0.85, 0.2, 1.0],
        "tree_green": [0.1, 0.5, 0.1, 1.0],
        "default": [0.4, 0.6, 0.3, 1.0],
    },
}

_BACKGROUND_COLORS: Dict[str, List[float]] = {
    "sky_blue": [0.53, 0.81, 0.92, 1.0],
    "space_black": [0.05, 0.05, 0.1, 1.0],
    "forest_green": [0.15, 0.35, 0.15, 1.0],
    "dungeon_dark": [0.1, 0.08, 0.12, 1.0],
    "sunset_orange": [1.0, 0.6, 0.3, 1.0],
    "warm_beige": [0.96, 0.9, 0.8, 1.0],
}


def _get_palette(theme: Optional[str], genre: str) -> Dict[str, List[float]]:
    if theme:
        theme_lower = theme.lower()
        if any(w in theme_lower for w in ["太空", "space", "宇宙"]):
            return _PALETTES["space"]
        if any(w in theme_lower for w in ["森林", "forest", "自然", "草"]):
            return _PALETTES["forest"]

    if genre == "shooter":
        return _PALETTES["space"]
    if genre in ("rpg", "runner"):
        return _PALETTES["forest"]
    return _PALETTES["default"]
