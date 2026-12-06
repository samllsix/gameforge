"""生成素材必须出现在主场景的外部资源里，而不是只落在 assets 目录。"""

from src.pipeline.assemble import assemble_playable


def test_player_sprite_is_referenced_by_main_scene(tmp_path):
    state = {
        "project_context": {"requirements": ""},
        "scene_description": {
            "scene_name": "GameScene",
            "camera": {"orthographic": True, "background_color": [0.4, 0.6, 0.9, 1]},
            "game_objects": [
                {
                    "name": "Player",
                    "type": "CharacterBody2D",
                    "role": "player",
                    "position": [0, 0, 0],
                    "color": [0.2, 0.4, 1, 1],
                    "components": [],
                }
            ],
        },
        "code_generated": {
            "scripts/player/player_controller.gd": "extends CharacterBody2D\n",
            "scenes/ui/hud.tscn": "[gd_scene load_steps=1 format=3]\n\n[node name=\"Hud\" type=\"CanvasLayer\"]\n",
        },
    }

    report = assemble_playable(state, str(tmp_path), use_ai=False)

    assert report["scene_written"] is True
    scene = (tmp_path / "scenes" / "main.tscn").read_text(encoding="utf-8")
    assert 'path="res://assets/gen/player.png"' in scene
    assert 'type="Texture2D"' in scene
    assert 'path="res://scenes/ui/hud.tscn"' in scene
    assert (tmp_path / "assets" / "gen" / "player.png").is_file()
    assert (tmp_path / "scripts" / "player" / "player_controller.gd").is_file()
    assert report["bound"]["player"] == "res://assets/gen/player.png"
    assert "res://scenes/ui/hud.tscn" in report["ui"]
    assert (tmp_path / "assets" / "gen" / "usage.json").is_file()
    desc = (tmp_path / "scenes" / "scene_description.json").read_text(encoding="utf-8")
    assert "Player" in desc
