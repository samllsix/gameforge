"""全局美术风格约束测试：所有生图 prompt 必须带《重生细胞》伪像素风。"""
from src.image.style import (
    GAMEFORGE_ART_NEGATIVE,
    GAMEFORGE_ART_STYLE,
    apply_art_style,
    build_art_style,
    load_art_bible,
)


def test_art_bible_file_is_readable():
    bible = load_art_bible()
    assert "重生细胞" in bible
    assert "Dead Cells" in bible
    assert "【最终可用 Prompt（英文）】" in bible


def test_style_appended_to_plain_prompt():
    out = apply_art_style("a cute chicken")
    assert out.startswith("a cute chicken")
    assert "Dead Cells" in out
    assert GAMEFORGE_ART_STYLE in out
    assert "no UI" in out


def test_style_is_idempotent():
    once = apply_art_style("a cute chicken")
    twice = apply_art_style(once)
    assert once == twice


def test_style_skips_prompt_already_declaring_dead_cells():
    original = "a knight, Dead Cells art style, dark rim light"
    assert apply_art_style(original) == original


def test_style_handles_empty_prompt():
    assert apply_art_style("") == ""


def test_default_uses_side_view_not_top_down():
    """缺省视角是横版侧视（主力品类 platformer）。"""
    out = apply_art_style("a cute chicken")
    assert "side view" in out
    assert "top-down" not in out


def test_camera_param_selects_view_phrase():
    out = apply_art_style("farm field", camera="top_down")
    assert "top-down view" in out
    out2 = apply_art_style("farm field", camera="2d_side_view")
    assert "side-scrolling" in out2


def test_genre_infers_camera_when_camera_missing():
    assert "side-scrolling" in apply_art_style("x", genre="platformer")
    assert "top-down view" in apply_art_style("x", genre="tower_defense")
    assert "top-down view" in apply_art_style("x", genre="platformer", camera="top_down")


def test_palette_base_selects_color_phrase():
    out = apply_art_style("x", palette_base="space_black")
    assert "deep space black palette" in out
    assert "warm limited color palette" not in out
    out2 = apply_art_style("x", palette_base="neon_purple")
    assert "neon purple and cyan" in out2


def test_unknown_camera_and_palette_fall_back():
    out = apply_art_style("x", camera="weird_mode", palette_base="not_a_palette")
    assert "side-scrolling" in out
    assert "dark purple-gray" in out


def test_slot_locks_character_composition():
    out = apply_art_style("knight", slot="player")
    assert "full body" in out
    assert "pure black background" in out


def test_slot_locks_background_layers():
    out = apply_art_style("dungeon", slot="background")
    assert "16:9" in out
    assert "three depth layers" in out


def test_style_idempotent_with_params():
    once = apply_art_style("a cute chicken", genre="platformer", palette_base="farm_green", camera="top_down")
    twice = apply_art_style(once, genre="shooter", palette_base="space_black")
    assert once == twice


def test_build_art_style_orders_base_camera_palette():
    style = build_art_style(genre="shooter", palette_base="lava_red")
    assert style.startswith(GAMEFORGE_ART_STYLE)
    assert "lava red and ember orange color palette" in style
    assert "top-down view" in style
    assert style.endswith(GAMEFORGE_ART_NEGATIVE)


def test_mcp_server_generate_image_applies_style(monkeypatch, tmp_path):
    from src.mcp.servers.image_server import ImageMCPServer
    server = ImageMCPServer(output_dir=str(tmp_path))
    server.ai_client = None
    server.ai_providers = []

    captured = {}

    def fake_generate_image(prompt, size=None, seed=None):
        captured["prompt"] = prompt
        return {"success": True, "prompt": prompt, "png_path": "x.png"}

    monkeypatch.setattr(server.generator, "generate_image", fake_generate_image)
    server.generate_image("a cute chicken", size=[64, 64])
    assert "Dead Cells" in captured["prompt"]


def test_mcp_server_passes_style_context(monkeypatch, tmp_path):
    from src.mcp.servers.image_server import ImageMCPServer
    server = ImageMCPServer(output_dir=str(tmp_path))
    server.ai_client = None
    server.ai_providers = []

    captured = {}

    def fake_generate_image(prompt, size=None, seed=None):
        captured["prompt"] = prompt
        return {"success": True, "prompt": prompt, "png_path": "x.png"}

    monkeypatch.setattr(server.generator, "generate_image", fake_generate_image)
    server.generate_image(
        "space corridor", size=[64, 64],
        genre="shooter", palette_base="space_black", camera="top_down",
    )
    assert "top-down view" in captured["prompt"]
    assert "deep space black palette" in captured["prompt"]
    assert "Dead Cells" in captured["prompt"]
