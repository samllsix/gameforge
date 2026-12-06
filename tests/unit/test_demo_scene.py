"""HTML 演示场景读取（不启动 Godot）。"""
import json

from src.api.main import _load_demo_scene


def test_load_demo_scene_ok(tmp_path):
    scenes = tmp_path / "scenes"
    scenes.mkdir(exist_ok=True)
    payload = {"scene_name": "Demo", "game_objects": [{"name": "Player"}]}
    (scenes / "scene_description.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    loaded = _load_demo_scene(str(tmp_path))
    assert loaded["scene_name"] == "Demo"
    assert len(loaded["game_objects"]) == 1


def test_load_demo_scene_missing(tmp_path):
    assert _load_demo_scene(str(tmp_path)) is None


def test_load_demo_scene_invalid_json(tmp_path):
    scenes = tmp_path / "scenes"
    scenes.mkdir(exist_ok=True)
    (scenes / "scene_description.json").write_text("{", encoding="utf-8")
    assert _load_demo_scene(str(tmp_path)) is None


def test_load_demo_scene_from_scene_ir(tmp_path):
    payload = {
        "scene_ir": {
            "scene_name": "FromIR",
            "genre": "platformer",
            "layout": "linear",
            "entities": [
                {"name": "Player", "role": "player", "count": 1, "spawn_zone": "left"},
                {"name": "Ground", "role": "ground", "count": 1, "spawn_zone": "bottom"},
            ],
        }
    }
    (tmp_path / ".scene_ir.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    loaded = _load_demo_scene(str(tmp_path))
    assert loaded is not None
    assert loaded["scene_name"] == "FromIR"
    names = [o.get("name") for o in loaded["game_objects"]]
    assert any(n and "Player" in n for n in names)
