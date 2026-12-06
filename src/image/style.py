"""GameForge - 全局美术风格约束

所有图像生成（AI 与程序化漏斗）统一经过这里拼接风格约束。
前提限制：config/prompts/art_bible_dead_cells.txt
《重生细胞》(Dead Cells) 现代伪像素风，拒绝星露谷式柔和平涂。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

# 风格标记：apply_art_style 用它做幂等判断，避免重复拼接
_STYLE_MARKER = "Dead Cells"

_BIBLE_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "prompts" / "art_bible_dead_cells.txt"
)

# 共性层：渲染、材质、光影（构图按 slot 追加）
GAMEFORGE_ART_STYLE = (
    "Dead Cells art style, high-end modern pixel art, "
    "3D-rendered-to-2D pixel painterly, chunky blocky brushstrokes with crisp stair-step pixel edges, "
    "torn tattered cloak with holes folds fiber grain and bright lit edges, "
    "pitted scratched riveted dark iron or rusted shackles with blocky specular highlights, "
    "dusky purple-gray skin with hard light-dark breaks, "
    "jagged nicked weapons with blade-edge gleam, "
    "pure black backdrop, dark purple-gray indigo and aged iron-brown shadows, "
    "sharp warm orange amber-gold rim light, cyan toxic-green magenta neon point lights, "
    "cold dark base plus warm neon highlight contrast"
)

GAMEFORGE_ART_NEGATIVE = (
    "no photorealism, no smooth 3D render, no flat vector, no 8-bit NES pixels, "
    "no glossy 3D plastic, no chibi, no cropped limbs, no busy background, "
    "no UI, no HUD, no text, no watermark, no blur"
)

# 相机视角 → prompt 短语（键与 SceneIR.CameraIR.mode 对齐）
_CAMERA_PHRASES: dict[str, str] = {
    "2d_side_view": "2D side-scrolling side view or 3/4 side view",
    "side": "2D side-scrolling side view or 3/4 side view",
    "side_view": "2D side-scrolling side view or 3/4 side view",
    "top_down": "top-down view",
    "isometric": "isometric view",
    "3d_third_person": "3d third-person view",
    "3d_first_person": "3d first-person view",
}

_DEFAULT_CAMERA = "2d_side_view"

_GENRE_CAMERA: dict[str, str] = {
    "platformer": "2d_side_view",
    "runner": "2d_side_view",
    "fighting": "2d_side_view",
    "shooter": "top_down",
    "tower_defense": "top_down",
    "rpg": "top_down",
    "farming_sim": "top_down",
}

_PALETTE_PHRASES: dict[str, str] = {
    "forest_green": "forest green dominated color palette with dark purple-gray shadows and warm orange rim light",
    "space_black": "deep space black palette with sparse cyan and warm orange highlights",
    "neon_purple": "neon purple and cyan color palette against charcoal black",
    "lava_red": "lava red and ember orange color palette against charcoal",
    "warm_beige": "aged brass and warm beige accents against dark indigo",
    "sky_blue": "cold cyan shafts against deep indigo shadows",
    "default": "dark purple-gray indigo iron-brown shadows with sharp warm orange amber-gold rim light and cyan toxic-green magenta accents",
}

_DEFAULT_PALETTE_PHRASE = (
    "dark purple-gray indigo iron-brown shadows with sharp warm orange amber-gold rim light "
    "and cyan toxic-green magenta accents"
)

_CHARACTER_SLOTS = frozenset({"player", "enemy", "npc", "boss"})
_PROP_SLOTS = frozenset({
    "pickup", "icon", "decoration", "part_head", "part_torso", "part_weapon",
})
_SCENE_SLOTS = frozenset({"background"})
_TILE_SLOTS = frozenset({"ground", "platform"})

_SLOT_PHRASES: dict[str, str] = {
    "player": (
        "3:4 or 1:1 character sprite, full body 3/4 side view or strict side view, "
        "crouching combat or alert pose, all limbs and weapons in frame, "
        "isolated on solid pure black background, plenty of margin"
    ),
    "enemy": (
        "3:4 or 1:1 monster sprite, full body 3/4 side view, tense combat pose, "
        "all limbs in frame, isolated on solid pure black background, plenty of margin"
    ),
    "npc": (
        "3:4 or 1:1 character sprite, full body 3/4 side view idle, "
        "isolated on solid pure black background, plenty of margin"
    ),
    "boss": (
        "3:4 or 1:1 boss monster sprite, full body threatening attack pose, "
        "isolated on solid pure black background, plenty of margin"
    ),
    "pickup": (
        "1:1 single collectible object centered, 60-70% of frame, "
        "30-45 degree view, isolated on solid pure black background, generous margin"
    ),
    "icon": (
        "1:1 skill or item icon, single object centered, 60-70% of frame, "
        "isolated on solid pure black background, generous margin for UI cutout"
    ),
    "decoration": (
        "1:1 single dungeon prop, centered, isolated on solid pure black background"
    ),
    "part_head": (
        "1:1 isolated head only, 3/4 side view, isolated on solid pure black background"
    ),
    "part_torso": (
        "1:1 isolated torso and arms only, 3/4 side view, isolated on solid pure black background"
    ),
    "part_weapon": (
        "1:1 single weapon, 30-45 degree view, centered 60-70% of frame, "
        "isolated on solid pure black background"
    ),
    "background": (
        "16:9 2D side-scrolling platformer environment slice, three depth layers: "
        "dark silhouette foreground (chains, debris), readable midground platforms and props, "
        "low-contrast foggy background with volumetric light shafts"
    ),
    "ground": (
        "side-view platformer ground tile, weathered cracked stone or wood, "
        "dungeon aging, readable top edge for footing"
    ),
    "platform": (
        "side-view floating platform tile, weathered material, readable silhouette"
    ),
    "sprite_sheet": (
        "3 to 4 keyframes in one sprite sheet, equal frame size, "
        "identical proportions clothing and colors, isolated on solid pure black background"
    ),
}


@lru_cache(maxsize=1)
def load_art_bible() -> str:
    """读取《重生细胞》美术资源生成协议全文。"""
    try:
        return _BIBLE_PATH.read_text(encoding="utf-8")
    except OSError:
        return GAMEFORGE_ART_STYLE


def _resolve_camera_phrase(camera: str | None, genre: str | None) -> str:
    key = (camera or "").strip().lower()
    if not key and genre:
        key = _GENRE_CAMERA.get(genre.strip().lower(), "")
    if not key:
        key = _DEFAULT_CAMERA
    return _CAMERA_PHRASES.get(key, _CAMERA_PHRASES[_DEFAULT_CAMERA])


def _resolve_slot_phrase(slot: str | None, prompt: str) -> str:
    key = (slot or "").strip().lower()
    text = (prompt or "").lower()
    if key in _SLOT_PHRASES:
        return _SLOT_PHRASES[key]
    if any(w in text for w in ("sprite sheet", "spritesheet", "animation", "keyframes", "序列帧", "动作帧")):
        return _SLOT_PHRASES["sprite_sheet"]
    if key in _CHARACTER_SLOTS:
        return _SLOT_PHRASES["player"]
    if key in _PROP_SLOTS:
        return _SLOT_PHRASES["pickup"]
    if key in _SCENE_SLOTS:
        return _SLOT_PHRASES["background"]
    if key in _TILE_SLOTS:
        return _SLOT_PHRASES["ground"]
    return ""


def build_art_style(
    genre: str | None = None,
    palette_base: str | None = None,
    camera: str | None = None,
    slot: str | None = None,
    prompt: str | None = None,
) -> str:
    """装配完整风格串：Dead Cells 底座 + 槽位构图 + 视角 + 调色 + 负向排除。"""
    parts = [
        GAMEFORGE_ART_STYLE,
        _resolve_slot_phrase(slot, prompt or ""),
        _resolve_camera_phrase(camera, genre),
        _PALETTE_PHRASES.get((palette_base or "").strip().lower(), "")
        or _DEFAULT_PALETTE_PHRASE,
        GAMEFORGE_ART_NEGATIVE,
    ]
    return ", ".join(p for p in parts if p)


def apply_art_style(
    prompt: str,
    *,
    genre: str | None = None,
    palette_base: str | None = None,
    camera: str | None = None,
    slot: str | None = None,
) -> str:
    """把《重生细胞》美术协议拼接到图像 prompt 后。

    幂等：prompt 已含 Dead Cells 标记时原样返回。
    """
    if not prompt:
        return prompt
    if _STYLE_MARKER in prompt:
        return prompt
    return f"{prompt.rstrip()}, {build_art_style(genre, palette_base, camera, slot, prompt)}"
