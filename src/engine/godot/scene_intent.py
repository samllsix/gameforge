"""M4-03：Scene IR 视觉意图 → 渲染层的桥接。

设计动机：`EntityIR` 新增 4 个 Optional 视觉字段（color/size/sprite/animation），
语义级「意图」而非精确值。精确值由各渲染层自己的规则产出，这里只负责把意图
解析成渲染层能直接用的形状。

独立成模块的原因：`scene_to_godot.py` 有 83KB / 2061 行，视觉意图的解析与
容错逻辑放在这里可避免该文件继续膨胀；同时两个渲染端
（scene_ir_to_desc / scene_to_godot）共用同一套解析，保证
「IR 声明暗红」在两个出口得到同一个 RGB。

所有函数对 None / 非法值一律返回 None 或 1.0（恒等），与 scene_ir.py 既有
validator 的宽松回退风格一致——IR 是 LLM 输出，永远假设值可能不可信。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.agents.scene_ir import (
    EntityIR,
    color_intent_to_rgba,
    normalize_color_intent,
    size_multiplier,
)


# ── 颜色 ────────────────────────────────────────────────────────────

def intent_to_rgb_255(value: Optional[str]) -> Optional[List[int]]:
    """归一化色意图 → 0-255 RGB；不可解析返回 None。

    渲染层（.tscn 的 Color(...)）用的是 0-255 整数，不是 0-1 浮点，
    所以在这里做一次换算并夹紧，避免调用方各自写转换。

    注意先过 ``normalize_color_intent``：``color_intent_to_rgba`` 只吃
    归一化值（色键 / #RRGGBB），原始中文色名（"暗红"）、英文同义词
    （crimson/navy）与 #RGB 短格式不过这层会全部解析为 None。
    """
    if not value:
        return None
    rgba = color_intent_to_rgba(normalize_color_intent(value))
    if rgba is None:
        return None
    return [
        max(0, min(255, round(rgba[0] * 255))),
        max(0, min(255, round(rgba[1] * 255))),
        max(0, min(255, round(rgba[2] * 255))),
    ]


def intent_to_rgba_01(value: Optional[str]) -> Optional[List[float]]:
    """归一化色意图 → 0-1 线性 RGBA；不可解析返回 None。

    给 scene_ir_to_desc 用（SceneObject.color 是 List[float] 0-1）。

    与 ``intent_to_rgb_255`` 同理先归一化：``color_intent_to_rgba``
    只吃归一化值，原始中文色名/英文同义词/#RGB 直接传会得 None。
    """
    if not value:
        return None
    return color_intent_to_rgba(normalize_color_intent(value))


# ── 尺寸 ────────────────────────────────────────────────────────────

def intent_multiplier(value: Optional[str]) -> float:
    """尺寸档位 → 倍率；None/非法返回 1.0（恒等）。"""
    return size_multiplier(value)


# ── 按 role 汇总 ────────────────────────────────────────────────────

def role_intents(entities: List[EntityIR]) -> Dict[str, Dict[str, Any]]:
    """按 role 汇总 IR 视觉意图。

    返回 {role: {"rgb": [r,g,b]|None, "rgba": [r,g,b,a]|None,
                 "mult": float, "sprite": str|None, "animation": str|None}}

    同时给出 0-255 与 0-1 两种颜色表示，两个渲染端各取所需，避免重复换算。

    同 role 多实体且意图不一致时取**首个**：.tscn 按 role 分区渲染，
    本就无法表达 per-entity 差异（per-entity 的部分由
    `ir_to_scene_description` 承担，那条路径是逐实体构建的）。

    没有任何显式意图的 role 不出现在结果里 —— 调用方 `intents.get(role, {})`
    拿到空 dict，行为与改动前完全一致。
    """
    out: Dict[str, Dict[str, Any]] = {}
    for e in entities:
        role = getattr(e, "role", None)
        if not role or role in out:
            continue
        rgb = intent_to_rgb_255(getattr(e, "color", None))
        rgba = intent_to_rgba_01(getattr(e, "color", None))
        mult = intent_multiplier(getattr(e, "size", None))
        raw_sprite = getattr(e, "sprite", None)
        sprite = (str(raw_sprite).strip() or None) if raw_sprite else None
        animation = getattr(e, "animation", None)
        if rgb is None and (not mult or mult == 1.0) and sprite is None and not animation:
            continue
        out[role] = {
            "rgb": rgb,
            "rgba": rgba,
            "mult": mult or 1.0,
            "sprite": sprite,
            "animation": animation,
        }
    return out


def normalize_sprite_hint(value: Optional[str]) -> Optional[str]:
    """贴图意图清洗：去空白、空串转 None。

    不做词表校验——自由文本是设计决策（受控词表会限制 LLM 表达，
    且 asset_forge 侧只做关键词包含匹配，容错比校验更重要）。
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None
