"""动画管线阶段 A/B/C：多源出帧、部件拼合、视频抽帧回落。"""
import json
from pathlib import Path

from PIL import Image

from src.engine.godot.character_anim import (
    ANIM_PROMPTS,
    _generate_ai_strip,
    build_player_animations,
    export_source_comparison,
)
from src.image.procedural.character_template import pose_sequence
from src.image.procedural.part_compositor import composite_pose
from src.image.video_frames import (
    extract_frames,
    register_video_provider,
    request_video_frames,
    unregister_video_provider,
    video_provider_available,
)


def _project(tmp_path: Path) -> Path:
    gen = tmp_path / "assets" / "gen"
    gen.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (64, 64), (180, 90, 40, 255)).save(gen / "player.png")
    return tmp_path


def _solid(color, size=48):
    return Image.new("RGBA", (size, size), color)


def test_template_source_writes_contract(tmp_path: Path):
    project = _project(tmp_path)
    result = build_player_animations(
        str(project), anim_source="template", prefer_ai=False, force=True,
    )
    assert result["ok"] is True
    assert result["source"] == "template"
    assert result["source_mode"] == "template"
    for anim, spec in ANIM_PROMPTS.items():
        frames = result["anims"][anim]["frames"]
        assert len(frames) == spec["frames"]
        assert result["anims"][anim]["source"] == "template"
        for frame in frames:
            path = project / "assets" / "gen" / "player" / Path(frame["path"]).name
            assert path.is_file()
            assert Image.open(path).size == (128, 128)
    meta = json.loads((project / "assets" / "gen" / "player_anim.json").read_text(encoding="utf-8"))
    assert meta["source"] == "template"
    run0 = Image.open(project / "assets" / "gen" / "player" / "run_0.png")
    run2 = Image.open(project / "assets" / "gen" / "player" / "run_2.png")
    assert list(run0.getdata()) != list(run2.getdata())


def test_ai_source_without_ai_stays_procedural(tmp_path: Path):
    project = _project(tmp_path)
    result = build_player_animations(
        str(project), anim_source="ai", prefer_ai=False, force=True,
    )
    assert result["source"] == "procedural"
    assert all(item["source"] == "procedural" for item in result["anims"].values())


def test_anim_switch_off_unchanged(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("GAMEFORGE_PLAYER_ANIM", "0")
    result = build_player_animations(str(tmp_path), anim_source="template", force=True)
    assert result == {"ok": False, "source": "disabled", "anims": {}}


def test_auto_falls_back_to_template_when_ai_fails(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        "src.engine.godot.character_anim._generate_ai_strip",
        lambda *a, **k: None,
    )
    project = _project(tmp_path)
    result = build_player_animations(str(project), anim_source="auto", prefer_ai=True, force=True)
    assert result["source"] == "template"


def test_auto_keeps_ai_strip_when_it_succeeds(monkeypatch, tmp_path: Path):
    project = _project(tmp_path)
    strip = tmp_path / "strip.png"
    image = Image.new("RGBA", (400, 80), (0, 0, 0, 0))
    for index, color in enumerate(((255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 0, 255))):
        Image.Image.paste(image, Image.new("RGBA", (100, 80), color), (index * 100, 0))
    image.save(strip)

    def _strip(*_a, **_k):
        image.save(strip)
        return str(strip)

    monkeypatch.setattr("src.engine.godot.character_anim._generate_ai_strip", _strip)
    result = build_player_animations(str(project), anim_source="auto", prefer_ai=True, force=True)
    assert result["anims"]["run"]["source"] == "ai_strip"
    assert result["source"] == "ai_strip"


def test_ai_strip_timeout_returns_none(monkeypatch, tmp_path: Path):
    import time

    class _SlowClient:
        def __init__(self, *a, **k):
            pass

        def generate_image(self, **k):
            time.sleep(0.35)
            return {"success": False}

    monkeypatch.setattr("src.image.ai_image_client.AIImageClient", _SlowClient)
    assert _generate_ai_strip(str(tmp_path), "idle", timeout=0.05) is None


def test_composite_uses_parts_and_falls_back(tmp_path: Path):
    project = _project(tmp_path)
    gen = project / "assets" / "gen"
    _solid((220, 40, 40, 255)).save(gen / "part_head.png")
    _solid((40, 90, 200, 255)).save(gen / "part_torso.png")
    _solid((180, 180, 180, 255)).save(gen / "part_weapon.png")
    pose = pose_sequence("humanoid", "idle", 1)[0]
    composed = composite_pose(pose, {
        "part_head": Image.open(gen / "part_head.png"),
        "part_torso": Image.open(gen / "part_torso.png"),
        "part_weapon": Image.open(gen / "part_weapon.png"),
    })
    assert composed is not None
    colors = {pixel[:3] for pixel in composed.getdata() if pixel[3] > 16}
    assert (220, 40, 40) in colors
    assert (40, 90, 200) in colors

    result = build_player_animations(
        str(project), anim_source="composite", prefer_ai=False, force=True,
    )
    assert result["source"] == "composite"

    (gen / "part_torso.png").unlink()
    failed = composite_pose(pose, {"part_head": Image.open(gen / "part_head.png")})
    assert failed is None
    fallback = build_player_animations(
        str(project), anim_source="composite", prefer_ai=False, force=True,
    )
    assert fallback["source"] == "template"


def test_video_source_without_provider_uses_template(tmp_path: Path):
    assert video_provider_available() is False
    assert request_video_frames(anim="idle", n_frames=2) is None
    project = _project(tmp_path)
    result = build_player_animations(
        str(project), anim_source="video", prefer_ai=False, force=True,
    )
    assert result["source"] == "template"
    assert result["video"]["fallback"] == "unavailable"
    assert "request_video_frames" in result["video"]["entrypoints"]


def test_video_provider_and_gif_extract(tmp_path: Path):
    frames = [
        Image.new("RGBA", (12, 12), color)
        for color in ((255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 0, 255))
    ]
    gif = tmp_path / "cycle.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=80, loop=0)
    picked = extract_frames(str(gif), 2)
    assert len(picked) == 2
    assert picked[0].getpixel((1, 1))[:3] == (255, 0, 0)
    assert picked[1].getpixel((1, 1))[:3] == (255, 255, 0)

    def _provider(*, anim, n_frames, prompt, **kwargs):
        return [Image.new("RGBA", (16, 16), (10, 20, 30, 255)) for _ in range(n_frames)]

    register_video_provider(_provider)
    try:
        project = _project(tmp_path / "proj")
        result = build_player_animations(
            str(project), anim_source="video", prefer_ai=False, force=True,
        )
        assert result["source"] == "video"
        assert "fallback" not in result["video"]
    finally:
        unregister_video_provider(_provider)


def test_comparison_sheet(tmp_path: Path):
    dest = tmp_path / "compare.png"
    path = export_source_comparison(str(dest))
    assert path == str(dest)
    image = Image.open(dest)
    assert image.size[0] > 128
    assert image.size[1] == 128 * 2


def test_forge_parts_when_enabled(monkeypatch, tmp_path: Path):
    from src.engine.godot import asset_forge
    from src.engine.godot.scene_to_godot import default_scene_ir

    monkeypatch.setenv("GAMEFORGE_ASSETS_ENABLED", "1")
    monkeypatch.setenv("GAMEFORGE_SMART_PROMPTS", "0")
    monkeypatch.setenv("GAMEFORGE_PLAYER_PARTS", "1")
    monkeypatch.setenv("GAMEFORGE_PLAYER_ANIM", "0")
    monkeypatch.setattr(asset_forge, "_providers_available", lambda: True)
    seen = {}

    def fake_generate_one(key, project_path, timeout, prompt=None, pixel_ctx=None, style_ctx=None,
                          reference_paths=None, out_key="", same_subject=False):
        seen[out_key or key] = prompt
        out = tmp_path / "assets" / "gen" / f"{out_key or key}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (32, 32), (1, 2, 3, 255)).save(out)
        return "res://assets/gen/" + (out_key or key) + ".png"

    monkeypatch.setattr(asset_forge, "_generate_one", fake_generate_one)
    monkeypatch.setattr(asset_forge, "_hue_variants_if_missing", lambda *a, **k: None)
    assets = asset_forge.forge_assets(default_scene_ir(theme="farm", genre="farming_sim"), str(tmp_path))
    assert "part_head" in assets
    assert "part_torso" in seen and "part_weapon" in seen
    assert "farmer" in seen["part_head"]
