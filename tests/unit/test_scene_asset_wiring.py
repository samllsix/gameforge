"""资源消费端恢复：GodotSceneBuilder 贴图绑定 / 像素空间 / baseline 正向检查。"""
from __future__ import annotations

import os
from pathlib import Path

from src.engine.godot.scene_asset_wiring import build_production_tscn, resolve_scene_ir
from src.engine.godot.scene_builder import DEFAULT_PIXEL_SCALE, GodotSceneBuilder


def _desc_with_role(role: str, color=None):
    return {
        "scene_name": "GameScene",
        "camera": {
            "orthographic": True,
            "position": [0, 0, 0],
            "background_color": [0.1, 0.2, 0.3, 1.0],
            "viewport_size": [640, 360],
        },
        "lighting": {"type": "directional", "intensity": 1.0},
        "game_objects": [
            {
                "name": "Player" if role == "player" else "Obj",
                "role": role,
                "type": "CharacterBody2D",
                "position": [-2.0, 0.0, 0.0],
                "scale": [1.0, 1.0, 1.0],
                "color": color or [0.2, 0.5, 1.0, 1.0],
                "components": [{"type": "BoxCollision", "properties": {"size": [1, 1]}}],
            }
        ],
    }


def _touch_png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 最小 PNG 头即可通过 isfile 校验（绑定层不解析像素）
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def test_default_pixel_scale_keeps_legacy_geometry():
    """不传 pixel_scale 时行为与改动前一致（兼容旧单测/路径）。"""
    desc = _desc_with_role("player")
    tscn = GodotSceneBuilder(godot_version=4).build_tscn(desc)
    assert "position = Vector2(-2.0, 0.0)" in tscn or "position = Vector2(-2, 0)" in tscn
    assert "zoom = Vector2(0.3, 0.3)" in tscn  # orthographic_size 默认映射
    assert 'type="Texture2D"' not in tscn


def test_pixel_scale_scales_position_size_and_camera():
    desc = _desc_with_role("player")
    tscn = GodotSceneBuilder(godot_version=4).build_tscn(
        desc, pixel_scale=DEFAULT_PIXEL_SCALE
    )
    # 位置 -2 * 32 = -64
    assert "position = Vector2(-64.0, 0.0)" in tscn
    # 玩家 Mesh 宽高 = 1*32
    assert "offset_right = 16.0" in tscn
    assert "offset_left = -16.0" in tscn
    # 相机 zoom=1 且对准实体中心
    assert "zoom = Vector2(1.0, 1.0)" in tscn
    assert "position = Vector2(-64.00, 0.00)" in tscn
    # 背景放大到至少 1600 宽，避免清屏色
    assert "offset_right = 800.0" in tscn


def test_binds_texture2d_for_role_when_assets_present(tmp_path):
    proj = tmp_path / "proj"
    player_png = proj / "assets" / "gen" / "player.png"
    bg_png = proj / "assets" / "gen" / "background.png"
    _touch_png(player_png)
    _touch_png(bg_png)

    assets = {
        "player": "res://assets/gen/player.png",
        "background": "res://assets/gen/background.png",
        # 不存在的文件不得绑定
        "enemy": "res://assets/gen/enemy.png",
    }
    desc = _desc_with_role("player")
    tscn = build_production_tscn(
        desc,
        project_path=str(proj),
        assets=assets,
        pixel_scale=32.0,
    )
    assert '[ext_resource type="Texture2D" path="res://assets/gen/player.png"' in tscn
    assert '[ext_resource type="Texture2D" path="res://assets/gen/background.png"' in tscn
    assert "enemy.png" not in tscn
    assert 'type="Sprite2D"' in tscn
    # 有贴图时色块透明
    assert "Color(0.2, 0.5, 1.0, 0.0)" in tscn


def test_missing_assets_falls_back_to_color_blocks(tmp_path):
    desc = _desc_with_role("enemy", color=[0.9, 0.1, 0.1, 1.0])
    tscn = build_production_tscn(
        desc,
        project_path=str(tmp_path),  # 无 assets/gen
        assets={"enemy": "res://assets/gen/enemy.png"},
        pixel_scale=32.0,
    )
    assert 'type="Texture2D"' not in tscn
    assert "Color(0.9, 0.1, 0.1, 1.0)" in tscn


def test_resolve_scene_ir_from_state_dict():
    state = {
        "scene_ir": {
            "scene_name": "GameScene",
            "genre": "platformer",
            "entities": [{"name": "Player", "role": "player"}],
        }
    }
    ir = resolve_scene_ir(state)
    assert ir is not None
    assert ir.genre == "platformer"
    assert resolve_scene_ir({}) is None
    assert resolve_scene_ir({"scene_ir": None}) is None


def test_baseline_texture_consumption_forward_check(tmp_path):
    from src.engine.godot.baseline_checker import check_project

    proj = tmp_path / "proj"
    (proj / "scenes").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "gen").mkdir(parents=True, exist_ok=True)
    _touch_png(proj / "assets" / "gen" / "player.png")
    # 场景只有 Script，没有 Texture2D → 必须抓住
    (proj / "scenes" / "main.tscn").write_text(
        '[gd_scene load_steps=2 format=3]\n'
        '[ext_resource type="Script" path="res://scripts/a.gd" id="1"]\n'
        '[node name="GameScene" type="Node2D"]\n',
        encoding="utf-8",
    )
    result = check_project(str(proj))
    failed = {f["check"] for f in result["failures"]}
    assert "texture_consumption" in failed


def test_baseline_texture_consumption_passes_when_bound(tmp_path):
    from src.engine.godot.baseline_checker import check_project

    proj = tmp_path / "proj2"
    (proj / "scenes").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "gen").mkdir(parents=True, exist_ok=True)
    _touch_png(proj / "assets" / "gen" / "player.png")
    (proj / "scenes" / "main.tscn").write_text(
        '[gd_scene load_steps=2 format=3]\n'
        '[ext_resource type="Texture2D" path="res://assets/gen/player.png" id="1"]\n'
        '[node name="GameScene" type="Node2D"]\n',
        encoding="utf-8",
    )
    result = check_project(str(proj))
    failed = {f["check"] for f in result["failures"]}
    assert "texture_consumption" not in failed


def test_baseline_texture_consumption_skips_when_no_gen_assets(tmp_path):
    from src.engine.godot.baseline_checker import check_project

    proj = tmp_path / "proj3"
    (proj / "scenes").mkdir(parents=True, exist_ok=True)
    (proj / "scenes" / "main.tscn").write_text(
        '[gd_scene load_steps=1 format=3]\n[node name="GameScene" type="Node2D"]\n',
        encoding="utf-8",
    )
    result = check_project(str(proj))
    failed = {f["check"] for f in result["failures"]}
    assert "texture_consumption" not in failed
