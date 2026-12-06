"""把生成结果收成一个 Godot 能加载的工程。

素材文件落在 assets/gen/ 还不算被游戏使用。本模块负责：

1. 把 code_generated 里的脚本和 UI 场景写到工程目录。
2. 有图像服务时走 asset_forge；没有则写纯色 PNG，保证每个槽位都有文件。
3. 用这些贴图重建 scenes/main.tscn，角色节点上出现 Texture2D。
4. 把 UI 场景作为 PackedScene 挂进主场景。
5. 写出 assets/gen/usage.json，列出实际被引用的路径。
"""

from __future__ import annotations

import json
import os
import re
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

import structlog

logger = structlog.get_logger()

_SLOT_COLOR = {
    "player": (66, 135, 245, 255),
    "enemy": (220, 72, 72, 255),
    "npc": (186, 140, 220, 255),
    "pickup": (240, 196, 48, 255),
    "decoration": (96, 168, 96, 255),
    "ground": (52, 140, 84, 255),
    "platform": (72, 168, 104, 255),
    "background": (126, 186, 232, 255),
}

_SLOT_SIZE = {
    "background": (64, 36),
    "pickup": (16, 16),
}


def assemble_playable(
    state: Dict[str, Any],
    project_path: str,
    *,
    use_ai: bool = True,
) -> Dict[str, Any]:
    """写盘并重绑主场景。auto_synth 模式走独立 Godot 工程组装器。"""
    if not project_path:
        return {"scene_written": False, "reason": "no_project_path"}

    genre = str((state.get("genre_match") or {}).get("genre") or "").lower()
    if state.get("auto_synth_spec") or genre == "auto_synth":
        from src.engine.godot.auto_synth_builder import assemble_auto_synth_project

        requirements = (state.get("project_context") or {}).get("requirements", "")
        return assemble_auto_synth_project(
            state.get("auto_synth_spec"),
            project_path,
            art_bundle=state.get("auto_synth_art"),
            use_ai_image=use_ai,
            requirements=requirements,
        )

    scene_desc = _scene_description(state)
    if not scene_desc:
        return {"scene_written": False, "reason": "no_scene_description"}

    os.makedirs(project_path, exist_ok=True)
    written_files = _write_code_files(state, project_path)
    _ensure_project_godot(project_path, scene_desc)

    scene_ir = _scene_ir(state)
    assets = _collect_assets(scene_ir, scene_desc, project_path, use_ai=use_ai)
    requirements = (state.get("project_context") or {}).get("requirements", "")

    from src.engine.godot.scene_asset_wiring import build_production_tscn

    tscn = build_production_tscn(
        scene_desc,
        scene_ir=scene_ir,
        project_path=project_path,
        assets=assets,
        requirements=requirements or "",
    )
    ui_paths = _ui_scene_paths(state, project_path)
    if ui_paths:
        tscn = _attach_packed_scenes(tscn, ui_paths)

    scenes_dir = os.path.join(project_path, "scenes")
    os.makedirs(scenes_dir, exist_ok=True)
    main_path = os.path.join(scenes_dir, "main.tscn")
    with open(main_path, "w", encoding="utf-8") as handle:
        handle.write(tscn)
    desc_path = os.path.join(scenes_dir, "scene_description.json")
    with open(desc_path, "w", encoding="utf-8") as handle:
        json.dump(scene_desc, handle, ensure_ascii=False, indent=2)

    bound = {
        slot: path
        for slot, path in assets.items()
        if path and path in tscn
    }
    usage = {
        "scene": "res://scenes/main.tscn",
        "bound": bound,
        "unbound": sorted(set(assets) - set(bound)),
        "ui_instanced": ui_paths,
        "files_written": written_files,
    }
    usage_path = os.path.join(project_path, "assets", "gen", "usage.json")
    os.makedirs(os.path.dirname(usage_path), exist_ok=True)
    with open(usage_path, "w", encoding="utf-8") as handle:
        json.dump(usage, handle, ensure_ascii=False, indent=2)

    logger.info(
        "pipeline.assemble",
        bound=sorted(bound),
        ui=len(ui_paths),
        files=len(written_files),
    )
    return {
        "scene_written": True,
        "scene_path": "res://scenes/main.tscn",
        "bound": bound,
        "ui": ui_paths,
        "files_written": written_files,
    }


def _scene_description(state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    desc = state.get("scene_description")
    if isinstance(desc, dict) and desc.get("game_objects") is not None:
        return desc
    raw = (state.get("code_generated") or {}).get("scenes/scene_description.json")
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            return parsed
    scene_ir = _scene_ir(state)
    if scene_ir is None:
        return None
    try:
        from src.agents.scene_ir_to_desc import ir_to_scene_description

        return ir_to_scene_description(scene_ir, state.get("file_metadata") or {})
    except Exception as exc:  # noqa: BLE001
        logger.warning("pipeline.scene_desc_failed", error=str(exc))
        return None


def _scene_ir(state: Dict[str, Any]) -> Any:
    from src.engine.godot.scene_asset_wiring import resolve_scene_ir

    return resolve_scene_ir(state)


def _write_code_files(state: Dict[str, Any], project_path: str) -> List[str]:
    written: List[str] = []
    root = os.path.abspath(project_path)
    for rel, content in (state.get("code_generated") or {}).items():
        if not isinstance(rel, str) or not isinstance(content, str):
            continue
        if not rel.endswith((".gd", ".tscn", ".json")):
            continue
        clean = rel.removeprefix("res://").replace("/", os.sep)
        dest = os.path.abspath(os.path.join(root, clean))
        try:
            if os.path.commonpath([root, dest]) != root:
                continue
        except ValueError:
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as handle:
            handle.write(content)
        written.append(clean.replace("\\", "/"))
    return written


def _ensure_project_godot(project_path: str, scene_desc: Dict[str, Any]) -> None:
    target = os.path.join(project_path, "project.godot")
    if os.path.isfile(target):
        return
    from src.engine.godot.scene_to_godot import _minimal_project_godot

    name = str(scene_desc.get("scene_name") or "GameScene")
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(_minimal_project_godot(name))


def _needed_slots(scene_ir: Any, scene_desc: Dict[str, Any]) -> List[str]:
    from src.engine.godot.scene_builder import _ROLE_TO_ASSET_SLOT

    slots = {"background"}
    entities = getattr(scene_ir, "entities", None) or []
    for entity in entities:
        role = getattr(entity, "role", None) or (entity.get("role") if isinstance(entity, dict) else "")
        slot = _ROLE_TO_ASSET_SLOT.get(str(role).lower())
        if slot:
            slots.add(slot)
    for obj in scene_desc.get("game_objects") or []:
        slot = _ROLE_TO_ASSET_SLOT.get(str(obj.get("role") or "").lower())
        if slot:
            slots.add(slot)
    return sorted(slots)


def _collect_assets(
    scene_ir: Any,
    scene_desc: Dict[str, Any],
    project_path: str,
    *,
    use_ai: bool,
) -> Dict[str, str]:
    assets: Dict[str, str] = {}
    if use_ai and scene_ir is not None:
        try:
            from src.engine.godot.scene_asset_wiring import forge_scene_assets

            assets.update(forge_scene_assets(scene_ir, project_path) or {})
        except Exception as exc:  # noqa: BLE001
            logger.warning("pipeline.forge_failed", error=str(exc))

    for slot in _needed_slots(scene_ir, scene_desc):
        if assets.get(slot):
            continue
        path = _write_solid_sprite(project_path, slot)
        if path:
            assets[slot] = path
    return assets


def _write_solid_sprite(project_path: str, slot: str) -> Optional[str]:
    color = _SLOT_COLOR.get(slot)
    if color is None:
        return None
    width, height = _SLOT_SIZE.get(slot, (32, 32))
    dest_dir = os.path.join(project_path, "assets", "gen")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, f"{slot}.png")
    if not os.path.isfile(dest):
        with open(dest, "wb") as handle:
            handle.write(_solid_png(width, height, color))
    return f"res://assets/gen/{slot}.png"


def _solid_png(width: int, height: int, rgba: Tuple[int, int, int, int]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    row = b"\x00" + bytes(rgba) * width
    raw = row * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _ui_scene_paths(state: Dict[str, Any], project_path: str) -> List[str]:
    found: List[str] = []
    for key in (state.get("code_generated") or {}):
        if not isinstance(key, str) or not key.endswith(".tscn"):
            continue
        rel = key.removeprefix("res://")
        if not rel.startswith("scenes/ui/"):
            continue
        if os.path.isfile(os.path.join(project_path, rel.replace("/", os.sep))):
            found.append("res://" + rel)
    for scene in (state.get("ui_scenes") or {}).values():
        if not isinstance(scene, dict):
            continue
        path = scene.get("file_path") or ""
        if isinstance(path, str) and path.endswith(".tscn") and path not in found:
            rel = path.removeprefix("res://")
            if os.path.isfile(os.path.join(project_path, rel.replace("/", os.sep))):
                found.append(path if path.startswith("res://") else "res://" + rel)
    return found


def _attach_packed_scenes(tscn: str, paths: List[str]) -> str:
    if not paths:
        return tscn
    lines = tscn.splitlines()
    if not lines:
        return tscn
    match = re.search(r"load_steps=(\d+)", lines[0])
    steps = int(match.group(1)) if match else 1
    lines[0] = re.sub(r"load_steps=\d+", f"load_steps={steps + len(paths)}", lines[0], count=1)
    ext_lines: List[str] = []
    node_lines: List[str] = []
    for index, path in enumerate(paths, start=1):
        ext_id = f"ui_{index}"
        ext_lines.append(
            f'[ext_resource type="PackedScene" path="{path}" id="{ext_id}"]'
        )
        name = os.path.splitext(os.path.basename(path))[0] or f"UI{index}"
        node_lines.append(
            f'[node name="{name}" parent="." instance=ExtResource("{ext_id}")]'
        )
    node_at = next((i for i, line in enumerate(lines) if line.startswith("[node")), len(lines))
    lines[node_at:node_at] = ext_lines + [""]
    if lines and lines[-1] != "":
        lines.append("")
    lines.extend(node_lines)
    return "\n".join(lines) + "\n"
