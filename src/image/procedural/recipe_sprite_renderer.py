"""DeepSeek sprite_recipe → Dead Cells 伪像素 PNG 渲染器。

当云端生图 API 不可用（IMAGE_PREFER_PROVIDER=none）时，把 DeepSeek 产出的
`sprite_recipe`（silhouette、palette、weapon、rim_hex、aura、stage_tier）
确定性渲染成可直接挂进 Godot `Sprite2D` 的高对比伪像素 PNG（最近邻整数倍放大、
硬朗黑描边、冷暗阴影 + 暖橙/毒绿/荧光青边缘光），保证每个进化阶段和不同材料
分支在游戏里肉眼立即可区分。
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, Iterable, Optional, Tuple

import structlog
from PIL import Image

logger = structlog.get_logger()

RGBA = Tuple[int, int, int, int]


def _hex_to_rgba(color: str, fallback: RGBA = (110, 90, 130, 255), alpha: int = 255) -> RGBA:
    text = (color or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(c * 2 for c in text)
    if len(text) == 6:
        try:
            return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), alpha)
        except ValueError:
            pass
    return (fallback[0], fallback[1], fallback[2], alpha)


def _mix(a: RGBA, b: RGBA, t: float) -> RGBA:
    t = max(0.0, min(1.0, t))
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
        int(a[3] + (b[3] - a[3]) * t),
    )


def _shade(c: RGBA, factor: float) -> RGBA:
    return (
        max(0, min(255, int(c[0] * factor))),
        max(0, min(255, int(c[1] * factor))),
        max(0, min(255, int(c[2] * factor))),
        c[3],
    )


class _PixelCanvas:
    """轻量逻辑像素画布，内置矩形、圆、斜线、硬朗描边与 Dead Cells 边缘光通道。"""

    def __init__(self, w: int, h: int, bg: RGBA = (0, 0, 0, 0)) -> None:
        self.w = w
        self.h = h
        self.img = Image.new("RGBA", (w, h), bg)
        self.px = self.img.load()

    def dot(self, x: int, y: int, color: RGBA) -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[x, y] = color

    def rect(self, x0: int, y0: int, x1: int, y1: int, color: RGBA) -> None:
        for y in range(max(0, y0), min(self.h, y1 + 1)):
            for x in range(max(0, x0), min(self.w, x1 + 1)):
                self.px[x, y] = color

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, color: RGBA) -> None:
        for y in range(max(0, int(cy - ry - 1)), min(self.h, int(cy + ry + 2))):
            for x in range(max(0, int(cx - rx - 1)), min(self.w, int(cx + rx + 2))):
                nx = (x - cx) / max(0.5, rx)
                ny = (y - cy) / max(0.5, ry)
                if nx * nx + ny * ny <= 1.0:
                    self.px[x, y] = color

    def line(self, x0: int, y0: int, x1: int, y1: int, color: RGBA, thick: int = 1) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(steps + 1):
            x = int(round(x0 + (x1 - x0) * i / steps))
            y = int(round(y0 + (y1 - y0) * i / steps))
            for dy in range(thick):
                for dx in range(thick):
                    self.dot(x + dx, y + dy, color)

    def apply_rim_and_outline(
        self,
        rim_color: RGBA,
        shadow_color: RGBA,
        outline_color: RGBA = (12, 8, 20, 255),
    ) -> None:
        """Dead Cells 质感核心：右上受光缘打亮为高饱和 rim，左下压暗，外圈加 1px 硬黑边。"""
        solid = {
            (x, y)
            for y in range(self.h)
            for x in range(self.w)
            if self.px[x, y][3] > 20
        }
        # 1) 方向性阴影与块状边缘光
        for x, y in list(solid):
            cur = self.px[x, y]
            # 右侧或上侧悬空 → 边缘光（Rim Light）
            right_empty = (x + 1, y) not in solid
            top_empty = (x, y - 1) not in solid
            left_empty = (x - 1, y) not in solid
            bottom_empty = (x, y + 1) not in solid
            if right_empty or top_empty:
                self.px[x, y] = _mix(cur, rim_color, 0.72 if (right_empty and top_empty) else 0.48)
            elif left_empty or bottom_empty:
                self.px[x, y] = _mix(cur, shadow_color, 0.42)

        # 2) 外圈 1px 深紫黑硬描边
        outline_pts = set()
        for x, y in solid:
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < self.w and 0 <= ny < self.h and (nx, ny) not in solid:
                    outline_pts.add((nx, ny))
        for x, y in outline_pts:
            self.px[x, y] = outline_color

    def upscale(self, scale: int) -> Image.Image:
        return self.img.resize((self.w * scale, self.h * scale), Image.Resampling.NEAREST)


def _draw_weapon(
    cv: _PixelCanvas,
    weapon: str,
    cx: int,
    cy: int,
    primary: RGBA,
    rim: RGBA,
    accent: RGBA,
) -> None:
    w = (weapon or "sword").lower()
    iron = (135, 142, 158, 255)
    iron_dark = (62, 60, 74, 255)
    if "axe" in w or "hammer" in w:
        # 重型长柄战斧 / 战锤
        cv.line(cx + 3, cy + 5, cx + 10, cy - 6, iron_dark, thick=1)
        cv.rect(cx + 8, cy - 8, cx + 12, cy - 3, iron)
        cv.rect(cx + 11, cy - 8, cx + 13, cy - 4, rim)
        if "shield" in w:
            cv.rect(cx - 7, cy - 2, cx - 3, cy + 5, primary)
            cv.rect(cx - 6, cy - 1, cx - 4, cy + 4, rim)
    elif "scythe" in w:
        # 弯曲骨镰
        cv.line(cx + 3, cy + 7, cx + 9, cy - 9, (188, 196, 210, 255), thick=1)
        cv.line(cx + 9, cy - 9, cx + 2, cy - 11, accent, thick=2)
        cv.line(cx + 2, cy - 11, cx - 2, cy - 8, rim, thick=1)
    elif "staff" in w or "cannon" in w:
        # 炼金法杖 / 浮空魔核
        cv.line(cx + 4, cy + 6, cx + 9, cy - 7, iron_dark, thick=1)
        cv.ellipse(cx + 9, cy - 8, 2.4, 2.4, accent)
        cv.dot(cx + 9, cy - 8, (255, 255, 255, 255))
    elif "toxic" in w or "dagger" in w:
        # 毒液双刃 + 滴液微粒
        cv.line(cx + 4, cy + 1, cx + 10, cy - 4, accent, thick=2)
        cv.line(cx - 4, cy + 2, cx - 9, cy - 2, rim, thick=1)
        cv.dot(cx + 9, cy - 1, accent)
        cv.dot(cx + 11, cy, rim)
    else:
        # 锯齿断刃长剑
        cv.line(cx + 4, cy + 2, cx + 11, cy - 5, iron, thick=2)
        cv.line(cx + 5, cy + 1, cx + 11, cy - 5, rim, thick=1)
        cv.rect(cx + 2, cy + 1, cx + 5, cy + 3, iron_dark)


def render_hero_sprite(recipe: Dict[str, Any]) -> Image.Image:
    """渲染主角阶段精灵（tier 1=96px, tier 2=112px, tier 3=128px）。"""
    tier = max(1, min(3, int(recipe.get("stage_tier", 1))))
    grid = {1: 24, 2: 28, 3: 32}[tier]
    cv = _PixelCanvas(grid, grid)

    primary = _hex_to_rgba(recipe.get("primary_hex", "#8b6b43"))
    secondary = _hex_to_rgba(recipe.get("secondary_hex", "#3c3348"))
    shadow = _hex_to_rgba(recipe.get("shadow_hex", "#181224"))
    rim = _hex_to_rgba(recipe.get("rim_hex", "#ff8c2b"))
    accent = _hex_to_rgba(recipe.get("accent_hex", "#46f0ff"))
    sil = str(recipe.get("silhouette", "prisoner")).lower()
    aura = str(recipe.get("aura", "none")).lower()

    cx = grid // 2 - 1
    cy = grid // 2 + 1

    # 1) 撕裂斗篷（向左后方飘散，形成 3/4 侧视战斗张力）
    cloak_w = 5 + tier
    for dy in range(-3, 7):
        spread = max(1, (dy + 4) // 2)
        cv.rect(cx - cloak_w - spread // 2, cy + dy - 2, cx - 1, cy + dy - 2, _shade(primary, 0.85 if dy < 2 else 0.7))
    # 披风撕裂锯齿缺口
    cv.dot(cx - cloak_w - 1, cy + 4, (0, 0, 0, 0))
    cv.dot(cx - cloak_w + 1, cy + 5, (0, 0, 0, 0))

    # 2) 双腿（微蹲战斗重心）
    cv.rect(cx - 3, cy + 3, cx - 1, cy + 7 + (tier - 1), secondary)
    cv.rect(cx + 1, cy + 3, cx + 3, cy + 7 + (tier - 1), _shade(secondary, 1.15))

    # 3) 躯干 + 阶段护甲轮廓分化
    torso_w = 3 + (1 if tier >= 2 else 0) + (1 if sil in {"ironclad", "juggernaut", "golem"} else 0)
    cv.rect(cx - torso_w, cy - 3, cx + torso_w - 1, cy + 3, secondary)
    cv.rect(cx - torso_w + 1, cy - 2, cx + torso_w - 2, cy + 1, primary)

    # 阶段 & 材料专属肩甲 / 炼金罐 / 肋骨饰件
    if sil in {"venom"}:
        # 肩部发光毒液罐
        cv.rect(cx - 4, cy - 5, cx - 2, cy - 2, accent)
        cv.dot(cx - 3, cy - 4, (255, 255, 255, 255))
    elif sil in {"ironclad", "juggernaut", "golem"}:
        # 厚重铆钉肩甲 + 尖刺
        cv.rect(cx - torso_w - 2, cy - 4, cx - torso_w + 1, cy - 1, (92, 96, 110, 255))
        cv.rect(cx + torso_w - 2, cy - 4, cx + torso_w + 1, cy - 1, (112, 118, 134, 255))
        cv.dot(cx - torso_w - 1, cy - 5, rim)
        cv.dot(cx + torso_w, cy - 5, rim)
    elif sil in {"reaper", "sovereign"}:
        # 肋骨纹与飘浮尖角冠
        cv.line(cx - 2, cy - 1, cx + 2, cy - 1, (215, 224, 235, 255))
        cv.line(cx - 2, cy + 1, cx + 2, cy + 1, (215, 224, 235, 255))

    # 4) 头部 + 兜帽 / 角盔 / 君主冠
    head_y = cy - 6
    cv.ellipse(cx, head_y, 2.6 + (0.4 if tier == 3 else 0), 2.6, shadow)
    cv.ellipse(cx - 0.5, head_y - 0.5, 2.3, 2.0, primary)
    if sil in {"sovereign", "juggernaut"} or tier >= 3:
        # 高阶角冠 / 魔冠
        cv.line(cx - 2, head_y - 2, cx - 4, head_y - 5, accent)
        cv.line(cx + 2, head_y - 2, cx + 4, head_y - 5, rim)
        cv.dot(cx, head_y - 4, accent)
    # 发光独眼 / 双眼
    cv.dot(cx + 1, head_y, accent)
    cv.dot(cx + 2, head_y, (255, 255, 255, 255))

    # 5) 武器
    _draw_weapon(cv, str(recipe.get("weapon", "sword")), cx, cy, primary, rim, accent)

    # 6) Dead Cells 边缘光 + 1px 硬黑描边
    cv.apply_rim_and_outline(rim, shadow)

    # 7) 高阶能量核心与悬浮微粒（画在描边外，营造发光感）
    if aura != "none" or tier >= 2:
        mote_pts: Iterable[Tuple[int, int]] = [
            (cx - torso_w - 3, cy - 6),
            (cx + torso_w + 3, cy - 7),
            (cx - 5, cy + 6),
            (cx + 6, cy + 5),
        ]
        for idx, (mx, my) in enumerate(mote_pts):
            if idx < tier + 1:
                cv.dot(mx, my, accent if idx % 2 == 0 else rim)
    if tier >= 3:
        # 三阶胸口自发光核心
        cv.dot(cx, cy - 1, accent)
        cv.dot(cx + 1, cy - 1, (255, 255, 255, 255))

    return cv.upscale(4)


def render_material_sprite(recipe: Dict[str, Any]) -> Image.Image:
    """渲染 1:1 合成材料图标（16×16 → 48×48）。"""
    cv = _PixelCanvas(16, 16)
    primary = _hex_to_rgba(recipe.get("primary_hex", "#39ff14"))
    shadow = _hex_to_rgba(recipe.get("shadow_hex", "#120d1c"))
    rim = _hex_to_rgba(recipe.get("rim_hex", "#b7ff7a"))
    shape = str(recipe.get("icon_shape", "shard")).lower()

    if shape == "vial":
        cv.rect(6, 2, 9, 4, (140, 125, 110, 255))
        cv.ellipse(7.5, 9.5, 4.2, 4.4, _shade(primary, 0.7))
        cv.ellipse(7.5, 10.2, 3.2, 3.0, primary)
        cv.dot(6, 8, (255, 255, 255, 255))
        cv.dot(9, 10, rim)
    elif shape == "gear":
        cv.ellipse(7.5, 7.5, 4.5, 4.5, primary)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            cv.dot(int(round(7.5 + math.cos(rad) * 5.2)), int(round(7.5 + math.sin(rad) * 5.2)), rim)
        cv.ellipse(7.5, 7.5, 1.8, 1.8, (0, 0, 0, 0))
    elif shape == "skull":
        cv.ellipse(7.5, 6.5, 4.2, 3.8, primary)
        cv.rect(5, 9, 10, 12, _shade(primary, 0.85))
        cv.dot(6, 7, shadow)
        cv.dot(9, 7, shadow)
        cv.dot(6, 7, rim)
        cv.dot(9, 7, rim)
    elif shape == "ember":
        cv.ellipse(7.5, 9.5, 3.8, 4.0, primary)
        cv.ellipse(7.5, 6.5, 2.5, 3.2, rim)
        cv.dot(7, 8, (255, 255, 255, 255))
    else:
        # 结晶 / 碎片
        cv.line(7, 2, 11, 8, primary, thick=2)
        cv.line(7, 2, 4, 8, _shade(primary, 0.75), thick=2)
        cv.line(4, 8, 7, 13, _shade(primary, 0.65), thick=2)
        cv.line(11, 8, 7, 13, primary, thick=2)
        cv.dot(7, 5, (255, 255, 255, 255))

    cv.apply_rim_and_outline(rim, shadow)
    return cv.upscale(3)


def render_enemy_sprite(recipe: Dict[str, Any]) -> Image.Image:
    """渲染怪物精灵（20×20 → 80×80）。"""
    cv = _PixelCanvas(20, 20)
    primary = _hex_to_rgba(recipe.get("primary_hex", "#584266"))
    secondary = _hex_to_rgba(recipe.get("secondary_hex", "#32223d"))
    shadow = _hex_to_rgba(recipe.get("shadow_hex", "#160d1f"))
    rim = _hex_to_rgba(recipe.get("rim_hex", "#ff5a36"))
    accent = _hex_to_rgba(recipe.get("accent_hex", "#52ff7f"))
    sil = str(recipe.get("silhouette", "beast")).lower()

    if sil == "slime":
        cv.ellipse(10, 12, 6.2, 5.0, primary)
        cv.ellipse(10, 10, 4.2, 3.0, _shade(primary, 1.25))
        cv.dot(7, 10, accent)
        cv.dot(12, 10, accent)
        cv.dot(8, 13, (235, 235, 240, 255))
    elif sil == "skeleton":
        cv.ellipse(10, 5, 3.0, 2.8, primary)
        cv.rect(8, 8, 12, 13, secondary)
        cv.line(8, 9, 12, 9, primary)
        cv.line(8, 11, 12, 11, primary)
        cv.rect(8, 14, 9, 17, primary)
        cv.rect(11, 14, 12, 17, primary)
        cv.line(13, 12, 17, 5, rim, thick=1)
        cv.dot(9, 5, accent)
        cv.dot(11, 5, accent)
    else:
        # 恶犬 / 猛兽 / 重甲怪
        cv.ellipse(9, 11, 5.5, 3.6, primary)
        cv.ellipse(14, 8, 3.0, 2.6, secondary)
        cv.rect(5, 13, 6, 17, secondary)
        cv.rect(12, 13, 13, 17, secondary)
        cv.line(5, 8, 3, 6, rim)
        cv.dot(15, 8, accent)
        cv.dot(16, 9, (255, 255, 255, 255))

    cv.apply_rim_and_outline(rim, shadow)
    return cv.upscale(4)


def render_fx_synth(recipe: Dict[str, Any]) -> Image.Image:
    """渲染合成变身能量光环（24×24 → 96×96）。"""
    cv = _PixelCanvas(24, 24)
    c1 = _hex_to_rgba(recipe.get("primary_hex", "#46f0ff"))
    c2 = _hex_to_rgba(recipe.get("secondary_hex", "#39ff14"))
    rim = _hex_to_rgba(recipe.get("rim_hex", "#ff8c2b"))
    cx, cy = 11.5, 11.5
    for y in range(24):
        for x in range(24):
            d = math.hypot(x - cx, y - cy)
            if 7.0 <= d <= 9.6:
                cv.dot(x, y, c1 if (x + y) % 2 == 0 else c2)
            elif 3.5 <= d <= 5.2:
                cv.dot(x, y, rim)
            elif d < 2.2:
                cv.dot(x, y, (255, 255, 255, 230))
    return cv.upscale(4)


def render_background(recipe: Dict[str, Any]) -> Image.Image:
    """渲染 16:9 三层景深地牢竞技场背景（160×90 → 640×360）。"""
    w, h = 160, 90
    cv = _PixelCanvas(w, h, bg=_hex_to_rgba(recipe.get("shadow_hex", "#0c0814")))
    p1 = _hex_to_rgba(recipe.get("primary_hex", "#1d162c"))
    p2 = _hex_to_rgba(recipe.get("secondary_hex", "#2e2442"))
    cyan = _hex_to_rgba(recipe.get("rim_hex", "#46f0ff"))
    warm = _hex_to_rgba(recipe.get("accent_hex", "#ff8c2b"))

    # 远景：紫黑渐变天空 + 哥特拱窗 + 斜射体积光
    for y in range(h):
        t = y / max(1, h - 1)
        row_col = _mix((12, 8, 22, 255), p1, t * 0.9)
        cv.rect(0, y, w - 1, y, row_col)

    for ax in (26, 78, 130):
        cv.rect(ax - 9, 16, ax + 9, 64, _mix(p1, (18, 28, 46, 255), 0.5))
        cv.ellipse(ax, 18, 9, 9, _mix(p1, (26, 46, 68, 255), 0.6))
        # 斜射冷青体积光
        for step in range(44):
            lx = ax - 4 + step // 2
            ly = 18 + step
            if 0 <= lx < w and 0 <= ly < h:
                cv.rect(lx, ly, min(w - 1, lx + 4), ly, _mix(cv.px[lx, ly], cyan, 0.14))

    # 中景：哥特石柱与火炬点光源
    for px_col in (10, 52, 106, 148):
        cv.rect(px_col - 4, 12, px_col + 4, 80, p2)
        cv.rect(px_col + 3, 12, px_col + 4, 80, _mix(p2, cyan, 0.25))
        # 火炬暖橙点光
        ty = 42
        cv.ellipse(px_col + 5, ty, 5, 5, _mix(p2, warm, 0.35))
        cv.dot(px_col + 5, ty, warm)
        cv.dot(px_col + 5, ty - 1, (255, 235, 160, 255))

    # 底部地牢石砖阴影带
    cv.rect(0, 74, w - 1, h - 1, (16, 12, 24, 255))

    # 前景：极暗垂挂铁链剪影
    for cx_chain in (4, 155, 36, 122):
        length = 28 if cx_chain in (4, 155) else 18
        for y in range(0, length):
            if y % 3 != 0:
                cv.rect(cx_chain, y, cx_chain + 1, y, (8, 5, 14, 255))

    return cv.upscale(4)


def render_ground(recipe: Dict[str, Any]) -> Image.Image:
    """渲染风化裂纹地牢石砖切片（32×16 → 128×64）。"""
    cv = _PixelCanvas(32, 16, bg=_hex_to_rgba(recipe.get("shadow_hex", "#120e1c")))
    stone = _hex_to_rgba(recipe.get("primary_hex", "#332c44"))
    moss = _hex_to_rgba(recipe.get("secondary_hex", "#203b31"))
    rim = _hex_to_rgba(recipe.get("rim_hex", "#62e2ff"))
    accent = _hex_to_rgba(recipe.get("accent_hex", "#46b868"))

    # 顶面受光边缘
    cv.rect(0, 0, 31, 1, _mix(stone, rim, 0.55))
    cv.rect(0, 2, 31, 15, stone)
    # 砖缝
    cv.rect(0, 8, 31, 8, (16, 12, 24, 255))
    for bx in (10, 22):
        cv.rect(bx, 2, bx, 8, (16, 12, 24, 255))
    for bx in (5, 16, 27):
        cv.rect(bx, 9, bx, 15, (16, 12, 24, 255))
    # 青苔斑块
    for mx in (3, 4, 14, 15, 25, 26):
        cv.rect(mx, 2, mx, 3, moss)
        cv.dot(mx, 2, accent)
    return cv.upscale(4)


def render_recipe_png(slot: str, entry: Dict[str, Any]) -> Image.Image:
    """按槽位类型分派对应的伪像素渲染器。"""
    recipe = dict(entry.get("sprite_recipe") or {})
    kind = str(entry.get("slot_kind") or "")
    if kind == "hero_stage" or slot.startswith("hero_"):
        return render_hero_sprite(recipe)
    if kind == "material" or slot.startswith("material_"):
        return render_material_sprite(recipe)
    if kind == "enemy" or slot.startswith("enemy_"):
        return render_enemy_sprite(recipe)
    if kind == "fx" or slot == "fx_synth":
        return render_fx_synth(recipe)
    if kind == "background" or slot == "background":
        return render_background(recipe)
    if kind == "ground" or slot == "ground":
        return render_ground(recipe)
    return render_hero_sprite(recipe)


def _ai_image_enabled() -> bool:
    prefer = (os.getenv("IMAGE_PREFER_PROVIDER") or "none").strip().lower()
    if prefer in {"", "none", "off", "0", "false", "no", "deepseek"}:
        return False
    return bool(
        os.getenv("DASHSCOPE_API_KEY")
        or os.getenv("STEP_API_KEY")
        or os.getenv("SENSENOVA_API_KEY")
    )


def render_auto_synth_assets(
    spec: Any,
    art_bundle: Dict[str, Dict[str, Any]],
    project_path: str,
    *,
    use_ai: bool = False,
) -> Dict[str, str]:
    """把全部阶段/材料/怪物美术落盘为 PNG，并写出可审计的 art_prompts.json。"""
    gen_dir = os.path.join(project_path, "assets", "gen")
    os.makedirs(gen_dir, exist_ok=True)

    ai_client = None
    if use_ai and _ai_image_enabled():
        try:
            from src.image.ai_image_client import AIImageClient

            ai_client = AIImageClient(output_dir=gen_dir, fallback_to_procedural=False)
            if not ai_client.get_available_providers():
                ai_client = None
        except Exception as exc:  # noqa: BLE001
            logger.warning("recipe_renderer.ai_init_failed", error=str(exc))
            ai_client = None

    bound_paths: Dict[str, str] = {}
    audit_log: Dict[str, Any] = {}

    for slot, entry in art_bundle.items():
        safe_slot = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in slot)
        dest_path = os.path.join(gen_dir, f"{safe_slot}.png")
        res_path = f"res://assets/gen/{safe_slot}.png"
        source = "recipe_renderer"

        # 未来充值生图 API 后，同一套 prompt_en 自动直通 AIImageClient
        if ai_client is not None and entry.get("prompt_en"):
            try:
                size = [1024, 576] if slot == "background" else [512, 512]
                res = ai_client.generate_image(
                    prompt=entry["prompt_en"],
                    size=size,
                    slot="player" if slot.startswith("hero_") else slot,
                )
                img_path = res.get("image_path") if isinstance(res, dict) else None
                if res.get("success") and img_path and os.path.isfile(img_path):
                    with Image.open(img_path) as im:
                        im.convert("RGBA").save(dest_path)
                    source = f"ai:{res.get('provider', 'unknown')}"
            except Exception as exc:  # noqa: BLE001
                logger.warning("recipe_renderer.ai_slot_failed", slot=slot, error=str(exc))

        if source == "recipe_renderer":
            img = render_recipe_png(slot, entry)
            img.save(dest_path)

        bound_paths[slot] = res_path
        audit_log[slot] = {
            "res_path": res_path,
            "source": source,
            "slot_kind": entry.get("slot_kind", ""),
            "protocol_zh": entry.get("protocol_zh", ""),
            "prompt_en": entry.get("prompt_en", ""),
            "sprite_recipe": entry.get("sprite_recipe", {}),
        }

    prompts_path = os.path.join(gen_dir, "art_prompts.json")
    with open(prompts_path, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "title": getattr(spec, "title", ""),
                "theme": getattr(spec, "theme", ""),
                "art_bible": "config/prompts/art_bible_dead_cells.txt",
                "slots": audit_log,
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )

    logger.info("recipe_renderer.complete", count=len(bound_paths), gen_dir=gen_dir)
    return bound_paths
