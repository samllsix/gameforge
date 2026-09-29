"""生产路径：场景 IR → 贴图生成 → .tscn 绑定（资源消费端恢复）。

背景：2026-09-25 起 `forge_assets` / `scene_to_godot.write_project` 失去生产调用方，
`.tscn` 只剩 ColorRect 色块。本模块把「生图 + 贴图绑定」重新挂回 workflow 的
headless 场景写盘路径（与 `GodotSceneBuilder` 协作，不再依赖 write_project）。

设计：
- 无 AI key / 关开关 / 生成失败 → assets 为空，行为回退色块（零阻断）
- pixel_scale 默认 32：把 IR 的「游戏单位」放大到像素空间，避免画面几乎全空
- 磁盘校验：只绑定真实存在的 assets/gen 文件，防悬空 Texture2D
- 音效：写 SFX autoload + 向常见脚本注入 SFX.play 调用（wav 消费端）
- M4-06：art_director 指导书 → EntityIR 视觉字段（color/sprite）
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Optional

import structlog

from src.engine.godot.scene_builder import DEFAULT_PIXEL_SCALE, GodotSceneBuilder

logger = structlog.get_logger()

# 脚本文件 → (播放点标记, sfx 名)：后处理注入 SFX.play
_SCRIPT_SFX_PATCHES = [
    ("scripts/player/player_controller.gd", [
        ("velocity.y = jump_velocity", 'SFX.play("jump")'),
        ("_health -= amount", 'SFX.play("death")'),
    ]),
    ("scripts/collectibles/coin_controller.gd", [
        ("queue_free()", 'SFX.play("coin")'),
    ]),
    ("scripts/game_manager.gd", [
        ("game_over.emit()", 'SFX.play("death")'),
        ("game_won.emit()", 'SFX.play("coin")'),
        ("get_tree().paused = false", 'SFX.play("click")'),
    ]),
]


def resolve_scene_ir(state: Optional[Dict[str, Any]]) -> Optional[Any]:
    """从 workflow state 取 SceneIR 对象；dict 时尽量还原。"""
    if not state:
        return None
    raw = state.get("scene_ir")
    if raw is None:
        return None
    if hasattr(raw, "entities"):
        return raw
    if isinstance(raw, dict):
        try:
            from src.agents.scene_ir import SceneIR

            # 只传 SceneIR 认识的键，避免 extra 字段炸校验
            fields = getattr(SceneIR, "model_fields", None)
            if fields:
                payload = {k: v for k, v in raw.items() if k in fields}
            else:
                payload = raw
            return SceneIR(**payload)
        except Exception as e:  # noqa: BLE001
            logger.warning("scene_asset_wiring.scene_ir_restore_failed", error=str(e))
            return None
    return None


def forge_scene_assets(
    scene_ir: Any,
    project_path: str,
    *,
    budget_seconds: float = 140.0,
) -> Dict[str, str]:
    """调用 asset_forge；任何失败返回 {}，不阻断场景落盘。"""
    if scene_ir is None or not project_path:
        return {}
    if os.getenv("GAMEFORGE_ASSETS_ENABLED", "1").strip().lower() in {"0", "false", "no"}:
        return {}
    try:
        from src.engine.godot.asset_forge import forge_assets

        assets = forge_assets(scene_ir, project_path, budget_seconds=budget_seconds) or {}
        if assets:
            logger.info(
                "scene_asset_wiring.assets_forged",
                project=project_path,
                keys=sorted(assets.keys()),
            )
        return assets
    except Exception as e:  # noqa: BLE001
        logger.warning("scene_asset_wiring.asset_forge_failed", error=str(e))
        return {}


def apply_art_director_to_ir(scene_ir: Any, requirements: str = "") -> Any:
    """M4-06：把 art_director 美术指导书落到 EntityIR 的 color/sprite 意图上。

    只填充仍为空的字段；失败原样返回（零阻断）。
    """
    if scene_ir is None or not hasattr(scene_ir, "entities"):
        return scene_ir
    try:
        from src.agents.art_director import plan_art

        plan = plan_art(scene_ir, requirements or None) or {}
    except Exception as e:  # noqa: BLE001
        logger.warning("scene_asset_wiring.art_plan_failed", error=str(e))
        return scene_ir

    # 槽位 → 角色（与 asset_forge._ROLE 语义对齐）
    slot_by_role = {
        "player": "player",
        "enemy": "enemy",
        "npc": "npc",
        "pickup": "pickup",
        "coin": "pickup",
        "decoration": "decoration",
        "ground": "ground",
        "platform": "platform",
        "boundary": "platform",
        "obstacle": "enemy",
    }
    try:
        for e in scene_ir.entities:
            role = (getattr(e, "role", "") or "").lower()
            slot = slot_by_role.get(role)
            if not slot:
                continue
            prompt = plan.get(slot)
            if not prompt:
                continue
            # 从英文提示里抠一个可识别的 sprite 关键词（首词/显著名词）
            hint = _sprite_hint_from_prompt(prompt)
            if hint and getattr(e, "sprite", None) in (None, ""):
                try:
                    e.sprite = hint
                except Exception:  # noqa: BLE001
                    pass
            # color：仅当提示里带明显颜色词时写入
            color = _color_from_prompt(prompt)
            if color and getattr(e, "color", None) in (None, ""):
                try:
                    e.color = color
                except Exception:  # noqa: BLE001
                    pass
        logger.info("scene_asset_wiring.art_applied", slots=len(plan))
    except Exception as e:  # noqa: BLE001
        logger.warning("scene_asset_wiring.art_apply_failed", error=str(e))
    return scene_ir


_COLOR_WORDS = [
    ("crimson", "暗红"), ("dark red", "暗红"), ("blood red", "暗红"),
    ("red", "红"), ("scarlet", "红"),
    ("orange", "橙"), ("amber", "橙"),
    ("yellow", "黄"), ("gold", "金"), ("golden", "金"),
    ("green", "绿"), ("lime", "绿"), ("forest", "绿"),
    ("teal", "青"), ("cyan", "青"), ("blue", "蓝"),
    ("navy", "暗蓝"), ("purple", "紫"), ("violet", "紫"),
    ("pink", "粉"), ("magenta", "品红"),
    ("white", "白"), ("black", "黑"), ("gray", "灰"), ("grey", "灰"),
    ("brown", "棕"),
]


def _color_from_prompt(prompt: str) -> Optional[str]:
    low = (prompt or "").lower()
    for en, zh in _COLOR_WORDS:
        if en in low:
            return zh
    return None


def _sprite_hint_from_prompt(prompt: str) -> Optional[str]:
    """从生图提示里取 1 个可作 sprite 关键词的词（跳过画法/风格/颜色词）。"""
    stop = {
        "single", "game", "sprite", "character", "full", "body", "front",
        "view", "standing", "pose", "centered", "frame", "creature", "monster",
        "cute", "young", "farmer", "adventurer", "pixel", "art", "style",
        "clean", "dark", "outline", "readable", "silhouette", "matching",
        "material", "feel", "consistent", "soft", "lighting", "direction",
        "the", "a", "an", "with", "and", "of", "for", "in", "on", "no",
        "text", "ui", "background", "wide", "parallax", "cozy", "platformer",
        "rolling", "hills", "barn", "windmill", "horizon", "fluffy", "clouds",
        "characters", "golden", "star", "coin", "slightly", "glowing",
        "collectible", "enemy", "player",
        "ground", "platform", "decoration", "npc", "icon", "mascot",
        "badge", "emblem", "bold", "readable", "square", "app", "logo",
        # 颜色词：sprite 关键词应是主体名词，不是颜色
        "red", "blue", "green", "yellow", "orange", "purple", "pink",
        "white", "black", "gray", "grey", "brown", "cyan", "teal",
        "gold", "golden", "navy", "violet", "magenta", "crimson",
        "lime", "scarlet", "amber",
    }
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_\-]+", prompt or "")
    for tok in tokens:
        low = tok.lower()
        if low in stop or len(low) < 3:
            continue
        return low
    return None


def ensure_audio_consumption(project_path: str, tscn_text: str = "") -> str:
    """音效消费端：SFX autoload + 脚本注入 + wav .import 桩。

    返回是否成功写入了至少一处消费点。
    """
    if not project_path:
        return tscn_text
    sfx_dir = os.path.join(project_path, "assets", "sfx")
    wavs = [f for f in (os.listdir(sfx_dir) if os.path.isdir(sfx_dir) else []) if f.endswith(".wav")]
    if not wavs:
        # 无音效文件时仍写 autoload，便于后续生成后立刻可用；不判失败
        pass

    # 1) SFX 脚本
    sfx_path = os.path.join(project_path, "scripts", "sfx_manager.gd")
    try:
        tpl = os.path.join(os.path.dirname(__file__), "templates", "sfx_manager.gd")
        with open(tpl, "r", encoding="utf-8") as f:
            content = f.read()
        os.makedirs(os.path.dirname(sfx_path), exist_ok=True)
        with open(sfx_path, "w", encoding="utf-8") as f:
            f.write(content)
    except OSError as e:
        logger.warning("scene_asset_wiring.sfx_script_write_failed", error=str(e))
        return tscn_text

    # 2) project.godot autoload
    cfg = os.path.join(project_path, "project.godot")
    try:
        with open(cfg, "r", encoding="utf-8") as f:
            text = f.read()
        if "SFX=" not in text and "SFX =" not in text:
            if "[autoload]" in text:
                text = text.replace(
                    "[autoload]",
                    '[autoload]\n\nSFX="*res://scripts/sfx_manager.gd"',
                    1,
                )
            else:
                text += '\n\n[autoload]\n\nSFX="*res://scripts/sfx_manager.gd"\n'
            with open(cfg, "w", encoding="utf-8") as f:
                f.write(text)
    except OSError as e:
        logger.warning("scene_asset_wiring.autoload_write_failed", error=str(e))

    # 3) 向已有脚本注入 SFX.play（幂等：已有 SFX.play 则跳过该点）
    injected = 0
    for rel, patches in _SCRIPT_SFX_PATCHES:
        path = os.path.join(project_path, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                body = f.read()
        except OSError:
            continue
        changed = False
        for anchor, call in patches:
            if call in body or anchor not in body:
                continue
            lines = body.splitlines(keepends=True)
            new_lines: List[str] = []
            inserted = False
            for line in lines:
                new_lines.append(line)
                if not inserted and anchor in line:
                    indent_m = re.match(r"[ \t]*", line)
                    indent = indent_m.group(0) if indent_m else ""
                    new_lines.append(f"{indent}{call}\n")
                    inserted = True
                    changed = True
            if inserted:
                body = "".join(new_lines)
        if changed:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(body)
                injected += 1
            except OSError:
                pass

    # 4) wav .import 桩
    for name in wavs:
        imp = os.path.join(sfx_dir, name + ".import")
        if os.path.isfile(imp):
            continue
        src = "res://assets/sfx/" + name
        try:
            with open(imp, "w", encoding="utf-8") as f:
                f.write(
                    "[remap]\n\n"
                    'importer="wav"\n'
                    'type="AudioStreamWAV"\n\n'
                    "[deps]\n\n"
                    f'source_file="{src}"\n\n'
                    "[params]\n\n"
                    "force/mono=false\n"
                    "force/max_rate=false\n"
                    "force/max_rate_hz=44100\n"
                    "compress/mode=0\n"
                    "compress/quality=0.5\n"
                    "loop_mode=0\n"
                    "loop_start=0\n"
                    "loop_end=-1\n"
                )
        except OSError:
            pass

    logger.info(
        "scene_asset_wiring.audio_wired",
        wavs=len(wavs),
        scripts_patched=injected,
        autoload="SFX",
    )
    return tscn_text


def build_production_tscn(
    scene_desc: Dict[str, Any],
    *,
    scene_ir: Any = None,
    project_path: str = "",
    assets: Optional[Dict[str, str]] = None,
    pixel_scale: float = DEFAULT_PIXEL_SCALE,
    hud_script_path: Optional[str] = None,
    requirements: str = "",
) -> str:
    """生产用 .tscn：像素空间 + 贴图绑定 + 音效消费 +（可选）HUD。"""
    if scene_ir is not None and requirements:
        scene_ir = apply_art_director_to_ir(scene_ir, requirements)

    builder = GodotSceneBuilder(godot_version=4)
    tscn = builder.build_tscn(
        scene_desc,
        assets=assets or {},
        pixel_scale=pixel_scale,
        project_path=project_path,
    )
    if hud_script_path:
        from src.engine.godot.scene_builder import ensure_hud_layer

        tscn = ensure_hud_layer(tscn, hud_script_path)

    # 音效：写 SFX 脚本 + 注入播放点（与 .tscn 无强耦合，但属同一生产写盘阶段）
    try:
        ensure_audio_consumption(project_path, tscn)
    except Exception as e:  # noqa: BLE001
        logger.warning("scene_asset_wiring.audio_failed", error=str(e))

    return tscn


def ensure_texture_import(project_path: str, editor_path: str) -> bool:
    """新 PNG 首次使用前 headless import（缺 .import 时运行时可能 No loader）。"""
    if not project_path or not editor_path:
        return False
    if not os.path.isdir(os.path.join(project_path, "assets", "gen")):
        return False
    try:
        from src.engine.godot.export_kit import ensure_imported

        return ensure_imported(project_path, editor_path)
    except Exception as e:  # noqa: BLE001
        logger.warning("scene_asset_wiring.ensure_imported_failed", error=str(e))
        return False
