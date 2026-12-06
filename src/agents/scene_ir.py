"""Scene IR（中间表示）— 场景的抽象描述，介于 GDM 和 scene_description.json 之间。

LLM 只需输出 Scene IR（少量字段、抽象语义），由后端确定性转换为 Unity 场景 JSON。
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator
from typing import Any, Dict, List, Optional

from src.agents.genre_specs import SUPPORTED_GENRE_IDS


# ═══════════════════════════════════════════════════════════════
#  Scene IR — LLM 输出的目标格式
# ═══════════════════════════════════════════════════════════════

# 12 个品类 id，与 genre_specs 注册表保持同步
_VALID_GENRES = set(SUPPORTED_GENRE_IDS)
_VALID_LAYOUTS = {"linear", "arena", "open_world", "grid", "room_based"}
_VALID_DIFFICULTIES = {"easy", "medium", "hard"}
_VALID_ROLES = {
    "player", "ground", "platform", "obstacle", "enemy", "npc",
    "pickup", "spawner", "manager", "decoration", "boundary", "camera",
}
_VALID_CAMERA_MODES = {"2d_side_view", "top_down", "3d_third_person", "3d_first_person"}
_VALID_SPAWN_ZONES = {"center", "top", "bottom", "left", "right", "random"}

# ── M4-03 视觉字段取值域 ──
# 语义级意图，不是精确值。非法值一律回退（与下面 role/spawn_zone 的
# validator 同风格）：IR 一旦开始承载精确值就变成第二份场景描述。
# size 保留 "medium" 作为恒等档：LLM 很可能显式输出 medium，
# 若视为非法回退会得到"看起来没生效"的困惑结果。
_SIZE_MULTIPLIER: Dict[str, float] = {
    "small": 0.5,
    "medium": 1.0,
    "large": 2.0,
    "huge": 3.0,
}
_VALID_SIZES = set(_SIZE_MULTIPLIER)
# animation 为受控词表："" / None / "none" 均表示无动画
_VALID_ANIMATIONS = {"none", "bob", "run", "spin", "float", "pulse", "flicker"}

# 中英文色名 → 归一化键。转换层（scene_ir_to_desc / scene_to_godot）
# 各自按自己的调色板语义解释同一键，这里只负责把 LLM 的多种写法归一。
_COLOR_NAMES: Dict[str, str] = {
    "红": "red", "暗红": "dark_red", "深红": "dark_red", "亮红": "red",
    "蓝": "blue", "暗蓝": "dark_blue", "深蓝": "dark_blue", "亮蓝": "blue", "天蓝": "sky_blue",
    "绿": "green", "暗绿": "dark_green", "深绿": "dark_green", "亮绿": "green", "草绿": "grass_green",
    "黄": "yellow", "金": "gold", "金色": "gold", "橙": "orange", "橙色": "orange",
    "紫": "purple", "紫色": "purple", "粉": "pink", "粉色": "pink",
    "白": "white", "白色": "white", "黑": "black", "黑色": "black", "灰": "gray", "灰色": "gray",
    "棕": "brown", "棕色": "brown", "青": "cyan", "青色": "cyan", "品红": "magenta",
    "red": "red", "dark_red": "dark_red", "crimson": "dark_red", "maroon": "dark_red",
    "blue": "blue", "dark_blue": "dark_blue", "navy": "dark_blue", "sky_blue": "sky_blue",
    "green": "green", "dark_green": "dark_green", "forest_green": "dark_green",
    "grass_green": "grass_green", "lime": "green",
    "yellow": "yellow", "gold": "gold", "golden": "gold",
    "orange": "orange", "purple": "purple", "violet": "purple",
    "pink": "pink", "white": "white", "black": "black",
    "gray": "gray", "grey": "gray", "brown": "brown",
    "cyan": "cyan", "teal": "cyan", "magenta": "magenta",
}

# 归一化色键 → 线性 RGBA（与 scene_ir_to_desc._PALETTES 的取值风格一致）
_COLOR_RGB: Dict[str, List[float]] = {
    "red": [0.9, 0.1, 0.1, 1.0],
    "dark_red": [0.55, 0.05, 0.05, 1.0],
    "blue": [0.2, 0.5, 1.0, 1.0],
    "dark_blue": [0.1, 0.2, 0.55, 1.0],
    "sky_blue": [0.53, 0.81, 0.92, 1.0],
    "green": [0.2, 0.8, 0.3, 1.0],
    "dark_green": [0.1, 0.45, 0.15, 1.0],
    "grass_green": [0.36, 0.62, 0.24, 1.0],
    "yellow": [1.0, 0.9, 0.1, 1.0],
    "gold": [1.0, 0.84, 0.0, 1.0],
    "orange": [1.0, 0.55, 0.1, 1.0],
    "purple": [0.6, 0.2, 0.8, 1.0],
    "pink": [1.0, 0.6, 0.8, 1.0],
    "white": [1.0, 1.0, 1.0, 1.0],
    "black": [0.05, 0.05, 0.05, 1.0],
    "gray": [0.6, 0.6, 0.6, 1.0],
    "brown": [0.4, 0.26, 0.13, 1.0],
    "cyan": [0.2, 0.9, 0.9, 1.0],
    "magenta": [1.0, 0.1, 0.8, 1.0],
}


def normalize_color_intent(value: Optional[str]) -> Optional[str]:
    """把 LLM 的颜色意图归一为色键或 ``#RRGGBB``；无法解析返回 None。

    接受：中英文色名（含修饰前缀，如"暗红"/dark_red）、``#RRGGBB`` / ``#RGB``。
    """
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text in _COLOR_RGB:
        return text
    if text in _COLOR_NAMES:
        return _COLOR_NAMES[text]
    if text.startswith("#"):
        hexpart = text[1:]
        if len(hexpart) == 3 and all(c in "0123456789abcdef" for c in hexpart):
            return "#" + "".join(c * 2 for c in hexpart)
        if len(hexpart) == 6 and all(c in "0123456789abcdef" for c in hexpart):
            return text
    return None


def color_intent_to_rgba(normalized: Optional[str]) -> Optional[List[float]]:
    """归一化色意图 → 线性 RGBA；不可解析返回 None。"""
    if not normalized:
        return None
    if normalized in _COLOR_RGB:
        return list(_COLOR_RGB[normalized])
    if normalized.startswith("#") and len(normalized) == 7:
        try:
            return [
                round(int(normalized[1:3], 16) / 255.0, 4),
                round(int(normalized[3:5], 16) / 255.0, 4),
                round(int(normalized[5:7], 16) / 255.0, 4),
                1.0,
            ]
        except ValueError:
            return None
    return None


def size_multiplier(value: Optional[str]) -> float:
    """尺寸档位 → 倍率；None/非法返回 1.0（恒等）。"""
    if value is None:
        return 1.0
    return _SIZE_MULTIPLIER.get(str(value).strip().lower(), 1.0)


def normalize_animation(value: Optional[str]) -> Optional[str]:
    """动画意图归一化；空串视为 None，非法值返回 None（本期仅 IR 携带）。"""
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text or text == "none":
        return None
    return text if text in _VALID_ANIMATIONS else None



class CameraIR(BaseModel):
    mode: str = "2d_side_view"
    follow_target: Optional[str] = "Player"
    background: str = "sky_blue"

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        if v not in _VALID_CAMERA_MODES:
            return "2d_side_view"
        return v


class EntityIR(BaseModel):
    name: str
    role: str
    count: int = 1
    spawn_zone: str = "center"
    script: Optional[str] = None

    # ── M4-03 视觉意图字段（全部 Optional，向后兼容零迁移）──
    # 语义级意图，不是精确值：精确值由转换层的色板/role 规则产出。
    # 非法值一律回退 None（宽松策略），与既有 validator 同风格。
    color: Optional[str] = None       # 色名（中/英）或 #RRGGBB
    size: Optional[str] = None        # small|medium|large|huge
    sprite: Optional[str] = None      # 贴图意图关键词（喂 asset_forge）
    animation: Optional[str] = None   # none|bob|run|spin|float|pulse|flicker

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        if v not in _VALID_ROLES:
            return "decoration"
        return v

    @field_validator("count")
    @classmethod
    def validate_count(cls, v: int) -> int:
        return max(1, v)

    @field_validator("spawn_zone")
    @classmethod
    def validate_spawn_zone(cls, v: str) -> str:
        if v not in _VALID_SPAWN_ZONES:
            return "center"
        return v

    @field_validator("color")
    @classmethod
    def validate_color(cls, v: Optional[str]) -> Optional[str]:
        """宽松校验：无法解析的色值回退 None，由转换层走 role 默认色。"""
        return normalize_color_intent(v)

    @field_validator("size")
    @classmethod
    def validate_size(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = str(v).strip().lower()
        return text if text in _VALID_SIZES else None

    @field_validator("animation")
    @classmethod
    def validate_animation(cls, v: Optional[str]) -> Optional[str]:
        return normalize_animation(v)

    @property
    def size_multiplier(self) -> float:
        """尺寸倍率；无意图/非法为 1.0（恒等）。"""
        return size_multiplier(self.size)

    @property
    def color_rgba(self) -> Optional[List[float]]:
        """颜色意图 → 线性 RGBA；无意图/非法为 None。"""
        return color_intent_to_rgba(self.color)

    @property
    def has_animation(self) -> bool:
        """是否声明了非 none 的动画意图。"""
        return self.animation is not None



class SceneIR(BaseModel):
    scene_name: str = "GameScene"
    genre: str = "platformer"
    layout: str = "linear"
    difficulty: str = "easy"
    camera: CameraIR = Field(default_factory=CameraIR)
    entities: List[EntityIR] = Field(default_factory=list)
    theme: Optional[str] = None

    @field_validator("genre")
    @classmethod
    def validate_genre(cls, v: str) -> str:
        if v not in _VALID_GENRES:
            return "platformer"
        return v

    @field_validator("layout")
    @classmethod
    def validate_layout(cls, v: str) -> str:
        if v not in _VALID_LAYOUTS:
            return "linear"
        return v

    @field_validator("difficulty")
    @classmethod
    def validate_difficulty(cls, v: str) -> str:
        if v not in _VALID_DIFFICULTIES:
            return "easy"
        return v


# ═══════════════════════════════════════════════════════════════
#  Scene Description — 最终输出的 schema 校验模型
# ═══════════════════════════════════════════════════════════════

class ComponentSpec(BaseModel):
    type: str
    properties: Dict[str, Any] = Field(default_factory=dict)


class CameraSpec(BaseModel):
    position: List[float] = Field(default_factory=lambda: [0, 1, -10])
    orthographic: bool = True
    orthographic_size: float = 6.0
    background_color: List[float] = Field(default_factory=lambda: [0.5, 0.8, 1.0, 1.0])


class LightingSpec(BaseModel):
    type: str = "directional"
    intensity: float = 1.0
    rotation: List[float] = Field(default_factory=lambda: [50, -30, 0])


class SceneObject(BaseModel):
    name: str
    type: str = "Empty"
    role: str = ""
    position: List[float] = Field(default_factory=lambda: [0, 0, 0])
    rotation: List[float] = Field(default_factory=lambda: [0, 0, 0])
    scale: List[float] = Field(default_factory=lambda: [1, 1, 1])
    tag: str = ""
    layer: int = 0
    is_static: bool = False
    sprite: Optional[str] = None
    color: Optional[List[float]] = None
    material: Optional[str] = None
    particle_effect: Optional[str] = None
    components: List[ComponentSpec] = Field(default_factory=list)
    children: List["SceneObject"] = Field(default_factory=list)


class SceneDescription(BaseModel):
    scene_name: str = "GameScene"
    new_scene: bool = True
    camera: CameraSpec = Field(default_factory=CameraSpec)
    lighting: LightingSpec = Field(default_factory=LightingSpec)
    game_objects: List[SceneObject] = Field(default_factory=list)


# ═══════════════════════════════════════════════════════════════
#  从 GDM 推断 Scene IR 的辅助函数
# ═══════════════════════════════════════════════════════════════

_GENRE_KEYWORDS: Dict[str, List[str]] = {
    "platformer": ["platformer", "platform", "跳", "jump", "横版", "平台", "side"],
    "shooter": ["shooter", "shoot", "射击", "bullet", "弹幕", "太空", "space"],
    "rpg": ["rpg", "回合", "turn", "角色扮演", "战斗", "quest", "冒险"],
    "puzzle": ["puzzle", "解谜", "谜题", "消除", "match", "益智"],
    "runner": ["runner", "跑酷", "无尽", "endless", "run", "疾跑"],
    "tower_defense": ["tower_defense", "塔防", "tower", "防御"],
    "auto_synth": ["auto_synth", "自动阻击", "合成变身", "材料合成", "进化合成", "自我行动"],
}


def infer_genre_from_gdm(gdm: Dict[str, Any]) -> str:
    """从 GDM 推断游戏类型，用于补全 SceneIR 缺失的 genre 字段。"""
    # 收集所有文本
    text = gdm.get("genre", "")
    for s in gdm.get("scenes", []):
        text += " " + str(s.get("purpose", ""))
    text += " " + gdm.get("core_loop", "")
    text += " " + gdm.get("camera_mode", "")
    text_lower = text.lower()

    best_genre = "platformer"
    best_score = 0
    for genre, keywords in _GENRE_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in text_lower)
        if score > best_score:
            best_score = score
            best_genre = genre

    return best_genre


def repair_scene_ir(raw: Dict[str, Any], gdm: Dict[str, Any]) -> SceneIR:
    """从原始 dict 创建 SceneIR，自动修复缺失/非法字段。"""
    if not raw.get("genre"):
        raw["genre"] = infer_genre_from_gdm(gdm)
    if not raw.get("scene_name"):
        raw["scene_name"] = "GameScene"
    if not raw.get("layout"):
        raw["layout"] = "linear"
    if not raw.get("difficulty"):
        raw["difficulty"] = "easy"
    if not raw.get("camera"):
        raw["camera"] = {}
    if not isinstance(raw.get("entities"), list):
        raw["entities"] = []

    return SceneIR(**raw)
