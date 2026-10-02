"""把 AI 部件图按体素骨架锚点拼成一帧。

锚点来自 humanoid 网格：头居中、躯干脚底对齐、武器居中。
头或躯干对不齐时返回 None，调用方回落模板帧。
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

from PIL import Image

from src.image.procedural.character_template import PART_BODY, PART_HEAD, PART_WEAPON, PoseGrid

# 部件文件名 → 网格代号与对齐方式
PART_ANCHORS = {
    "part_head": (PART_HEAD, "center"),
    "part_torso": (PART_BODY, "feet"),
    "part_weapon": (PART_WEAPON, "center"),
}
_REQUIRED_PARTS = ("part_head", "part_torso")


def _opaque_bbox(image: Image.Image) -> Optional[Tuple[int, int, int, int]]:
    rgba = image.convert("RGBA")
    return rgba.getbbox()


def _anchor_box(grid: PoseGrid, code: str, edge: int) -> Optional[Tuple[int, int, int, int]]:
    xs = []
    ys = []
    for y, row in enumerate(grid.cells):
        for x, cell in enumerate(row):
            if cell == code:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    height = max(grid.height, len(grid.cells), 1)
    width = max(grid.width, max((len(row) for row in grid.cells), default=1), 1)
    scale = edge / max(width, height)
    x0 = int(min(xs) * scale)
    y0 = int(min(ys) * scale)
    x1 = int((max(xs) + 1) * scale)
    y1 = int((max(ys) + 1) * scale)
    if x1 <= x0:
        x1 = x0 + 1
    if y1 <= y0:
        y1 = y0 + 1
    return x0, y0, min(edge, x1), min(edge, y1)


def _coverage(image: Image.Image, box: Tuple[int, int, int, int]) -> float:
    x0, y0, x1, y1 = box
    crop = image.crop((x0, y0, x1, y1))
    opaque = sum(1 for pixel in crop.getdata() if pixel[3] > 16)
    area = max(1, (x1 - x0) * (y1 - y0))
    return opaque / area


def composite_pose(
    grid: PoseGrid,
    parts: Dict[str, Image.Image],
    edge: int = 128,
) -> Optional[Image.Image]:
    """按骨架把部件贴到 edge×edge 画布。头/躯干覆盖不足则失败。"""
    if any(name not in parts or parts[name] is None for name in _REQUIRED_PARTS):
        return None
    canvas = Image.new("RGBA", (edge, edge), (0, 0, 0, 0))
    placed_required = True
    for name, (code, align) in PART_ANCHORS.items():
        part = parts.get(name)
        box = _anchor_box(grid, code, edge)
        if part is None or box is None:
            if name in _REQUIRED_PARTS:
                placed_required = False
            continue
        fitted = _fit_part(part, box)
        if fitted is None:
            if name in _REQUIRED_PARTS:
                placed_required = False
            continue
        x0, y0, x1, y1 = box
        pw, ph = fitted.size
        if align == "feet":
            left = x0 + max(0, (x1 - x0 - pw) // 2)
            top = y1 - ph
        else:
            left = x0 + (x1 - x0 - pw) // 2
            top = y0 + (y1 - y0 - ph) // 2
        canvas.alpha_composite(fitted, (max(0, left), max(0, top)))
    if not placed_required:
        return None
    for name in _REQUIRED_PARTS:
        code = PART_ANCHORS[name][0]
        box = _anchor_box(grid, code, edge)
        if box is None or _coverage(canvas, box) < 0.12:
            return None
    if canvas.getbbox() is None:
        return None
    return canvas


def _fit_part(part: Image.Image, box: Tuple[int, int, int, int]) -> Optional[Image.Image]:
    image = part.convert("RGBA")
    bbox = _opaque_bbox(image)
    if bbox is None:
        return None
    image = image.crop(bbox)
    box_w = max(1, box[2] - box[0])
    box_h = max(1, box[3] - box[1])
    scale = min(box_w / image.width, box_h / image.height)
    width = max(1, int(image.width * scale))
    height = max(1, int(image.height * scale))
    return image.resize((width, height), Image.NEAREST)
