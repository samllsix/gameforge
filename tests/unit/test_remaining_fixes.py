"""M4-04/05/06 + 音效消费端 + 玩家动画挂载。"""
from __future__ import annotations

import json
from pathlib import Path

from src.agents.scene_ir import EntityIR, SceneIR
from src.agents.scene_ir_to_desc import ir_to_scene_description
from src.agents.scene_templates import fill_template, match_template, template_count
from src.engine.godot.scene_asset_wiring import (
    apply_art_director_to_ir,
    build_production_tscn,
    ensure_audio_consumption,
)


def test_template_count_covers_genre_specs():
    """M4-04：模板数应覆盖 genre_specs，而不是只有 5 套。"""
    from src.agents.genre_specs import SUPPORTED_GENRE_IDS

    n = template_count()
    assert n >= len(SUPPORTED_GENRE_IDS), f"templates={n} < genres={len(SUPPORTED_GENRE_IDS)}"
    gdm = {"genre": "snake", "entities": [], "core_loop": "吃食物变长"}
    name = match_template(gdm)
    assert name == "snake"
    ir = fill_template(name, gdm)
    assert ir.genre == "snake"
    assert ir.entities, "snake 模板应有实体"


def test_fill_template_matches_genre_blueprint():
    gdm = {"genre": "shooter", "entities": [], "core_loop": "射击敌人"}
    name = match_template(gdm)
    assert name == "shooter"
    ir = fill_template(name, gdm)
    roles = {e.role for e in ir.entities}
    assert "player" in roles
    assert "enemy" in roles


def test_layout_positions_parameterized_not_identical():
    """M4-05：同结构不同品类/实体名 → 坐标应有差异（可复现但不雷同）。"""

    def pos_of(genre, ename):
        ir = SceneIR(
            scene_name="GameScene",
            genre=genre,
            layout="linear",
            camera={"mode": "2d_side_view", "background": "sky_blue"},
            entities=[
                EntityIR(name=ename, role="pickup", count=2, spawn_zone="random"),
            ],
        )
        desc = ir_to_scene_description(ir)
        objs = [o for o in desc["game_objects"] if o.get("role") == "pickup"]
        return [tuple(o["position"]) for o in objs]

    a = pos_of("platformer", "Coin")
    b = pos_of("platformer", "Gem")
    c = pos_of("runner", "Coin")
    assert a != b, "同品类不同实体名坐标应参数化"
    assert a != c, "不同品类同名实体坐标应参数化"
    assert pos_of("platformer", "Coin") == a


def test_apply_art_director_sets_visual_fields(monkeypatch):
    """M4-06：plan_art 结果写入 EntityIR.color/sprite。"""

    def fake_plan(scene_ir, requirements=None):
        return {
            "player": "blue knight sprite",
            "enemy": "red slime creature",
            "pickup": "gold coin",
            "ground": "brown dirt",
            "platform": "gray stone",
        }

    import src.agents.art_director as ad
    monkeypatch.setattr(ad, "plan_art", fake_plan)

    ir = SceneIR(
        scene_name="GameScene",
        genre="platformer",
        entities=[
            EntityIR(name="Player", role="player"),
            EntityIR(name="Slime", role="enemy"),
            EntityIR(name="Coin", role="pickup"),
        ],
    )
    out = apply_art_director_to_ir(ir, "做一个平台跳跃")
    by_role = {e.role: e for e in out.entities}
    assert by_role["player"].sprite == "knight"
    assert by_role["enemy"].sprite == "slime"
    assert by_role["player"].color == "蓝"
    assert by_role["enemy"].color == "红"


def test_audio_consumption_wires_sfx_autoload(tmp_path):
    proj = tmp_path / "proj"
    (proj / "scripts").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "sfx").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "sfx" / "jump.wav").write_bytes(b"RIFF")
    (proj / "assets" / "sfx" / "coin.wav").write_bytes(b"RIFF")
    (proj / "project.godot").write_text(
        'config_version=5\n\n[application]\n\nrun/main_scene="res://scenes/main.tscn"\n',
        encoding="utf-8",
    )
    player = proj / "scripts" / "player" / "player_controller.gd"
    player.parent.mkdir(parents=True, exist_ok=True)
    player.write_text(
        "extends CharacterBody2D\n\nfunc _physics_process(delta):\n"
        "    velocity.y = jump_velocity\n"
        "    move_and_slide()\n",
        encoding="utf-8",
    )
    coin = proj / "scripts" / "collectibles" / "coin_controller.gd"
    coin.parent.mkdir(parents=True, exist_ok=True)
    coin.write_text(
        "extends Area2D\n\nfunc _on_body_entered(body):\n    queue_free()\n",
        encoding="utf-8",
    )

    ensure_audio_consumption(str(proj))

    assert (proj / "scripts" / "sfx_manager.gd").is_file()
    cfg = (proj / "project.godot").read_text(encoding="utf-8")
    assert "SFX=" in cfg
    ptxt = player.read_text(encoding="utf-8")
    assert 'SFX.play("jump")' in ptxt
    ctxt = coin.read_text(encoding="utf-8")
    assert 'SFX.play("coin")' in ctxt
    assert (proj / "assets" / "sfx" / "jump.wav.import").is_file()
    ensure_audio_consumption(str(proj))
    assert player.read_text(encoding="utf-8").count('SFX.play("jump")') == 1


def test_player_animation_mounted_as_animated_sprite2d(tmp_path):
    """有 player_anim.json 时挂 AnimatedSprite2D（player_controller 查直接子节点）。"""
    proj = tmp_path / "proj"
    gen = proj / "assets" / "gen" / "player"
    gen.mkdir(parents=True, exist_ok=True)
    (gen / "idle_0.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
    (gen / "idle_1.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
    (proj / "assets" / "gen" / "player_anim.json").write_text(
        json.dumps({
            "ok": True,
            "frame_edge": 128,
            "anims": {
                "idle": {
                    "fps": 4,
                    "loop": True,
                    "frames": [
                        {"path": "res://assets/gen/player/idle_0.png", "index": 0},
                        {"path": "res://assets/gen/player/idle_1.png", "index": 1},
                    ],
                }
            },
        }),
        encoding="utf-8",
    )
    desc = {
        "scene_name": "GameScene",
        "camera": {"orthographic": True, "background_color": [0.2, 0.4, 0.8, 1.0]},
        "game_objects": [
            {
                "name": "Player",
                "role": "player",
                "type": "CharacterBody2D",
                "position": [0, 0, 0],
                "scale": [1, 1, 1],
                "color": [0.2, 0.5, 1.0, 1.0],
            }
        ],
    }
    assets = {"player": "res://assets/gen/player.png"}
    (proj / "assets" / "gen" / "player.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
    tscn = build_production_tscn(
        desc,
        project_path=str(proj),
        assets=assets,
        pixel_scale=32.0,
    )
    assert 'type="AnimatedSprite2D"' in tscn
    assert 'parent="Player"' in tscn
    assert "SpriteFrames" in tscn
    assert '[node name="Sprite" type="Sprite2D" parent="Player"]' not in tscn


def test_build_production_tscn_wires_audio(tmp_path):
    proj = tmp_path / "p2"
    (proj / "scripts").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "sfx").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "sfx" / "jump.wav").write_bytes(b"RIFF")
    (proj / "project.godot").write_text(
        'config_version=5\n\n[application]\n\nrun/main_scene="res://scenes/main.tscn"\n',
        encoding="utf-8",
    )
    desc = {
        "scene_name": "GameScene",
        "camera": {"orthographic": True, "background_color": [0.1, 0.1, 0.1, 1.0]},
        "game_objects": [
            {"name": "Player", "role": "player", "type": "CharacterBody2D", "position": [0, 0, 0]}
        ],
    }
    tscn = build_production_tscn(desc, project_path=str(proj), pixel_scale=32.0)
    assert (proj / "scripts" / "sfx_manager.gd").is_file()
    assert "SFX=" in (proj / "project.godot").read_text(encoding="utf-8")
    assert tscn


def test_baseline_audio_consumption_forward(tmp_path):
    from src.engine.godot.baseline_checker import check_project

    proj = tmp_path / "audio_proj"
    (proj / "scenes").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "sfx").mkdir(parents=True, exist_ok=True)
    (proj / "assets" / "sfx" / "jump.wav").write_bytes(b"RIFF")
    (proj / "scenes" / "main.tscn").write_text(
        '[gd_scene load_steps=1 format=3]\n[node name="GameScene" type="Node2D"]\n',
        encoding="utf-8",
    )
    (proj / "scripts").mkdir(parents=True, exist_ok=True)
    (proj / "scripts" / "game_manager.gd").write_text("extends Node\n", encoding="utf-8")

    result = check_project(str(proj))
    failed = {f["check"] for f in result["failures"]}
    assert "audio_consumption" in failed

    (proj / "scripts" / "game_manager.gd").write_text(
        "extends Node\nfunc f():\n    SFX.play(\"jump\")\n",
        encoding="utf-8",
    )
    result2 = check_project(str(proj))
    failed2 = {f["check"] for f in result2["failures"]}
    assert "audio_consumption" not in failed2
