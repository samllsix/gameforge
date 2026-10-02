"""机械验收门禁测试。"""
from src.engine.godot.scene_to_godot import default_scene_ir, write_project


def _make_project(tmp_path):
    write_project(str(tmp_path), default_scene_ir(), width=320, height=180)

def test_generated_project_passes_baseline(tmp_path):
    from src.engine.godot.baseline_checker import check_project

    _make_project(tmp_path)
    result = check_project(str(tmp_path))
    assert result["ok"], f"基线检查失败: {result['failures']}"
    assert "player_input" in result["passed"]
    assert "score_loop" in result["passed"]
    assert "sfx_assets" in result["passed"]


def test_checker_detects_missing_pieces(tmp_path):
    from src.engine.godot.baseline_checker import check_project

    _make_project(tmp_path)
    # 拆掉音效与导出预设 → 两项必须被抓住（bgm 也算音效，须整目录清掉）
    import shutil

    shutil.rmtree(tmp_path / "assets" / "sfx")
    (tmp_path / "export_presets.cfg").unlink()
    result = check_project(str(tmp_path))
    assert not result["ok"]
    failed = {f["check"] for f in result["failures"]}
    assert "sfx_assets" in failed
    assert "export_presets" in failed


def test_checker_detects_dangling_ext_resource(tmp_path):
    from src.engine.godot.baseline_checker import check_project

    _make_project(tmp_path)
    tscn = tmp_path / "scenes" / "main.tscn"
    content = tscn.read_text(encoding="utf-8")
    content = content.replace(
        '[ext_resource type="Script" path="res://addons/gameforge/runtime/game_flow.gd"',
        '[ext_resource type="Script" path="res://addons/gameforge/runtime/missing_flow.gd"',
    )
    tscn.write_text(content, encoding="utf-8")
    result = check_project(str(tmp_path))
    assert not result["ok"]
    assert any(f["check"] == "ext_resources" for f in result["failures"])


# ═══════════════ 新结构（code_generator 流水线）双模兼容 ═══════════════
# 2026-09-28：流水线换代后新项目只有 scripts/ 树（无 addons scaffold），
# 检查器必须按「老 scaffold OR 新结构」判定，否则每个新项目都过不了门禁。


def _make_new_structure_project(tmp_path, *, attach_scripts=True, pause=True):
    """造一个最小但完整的新结构项目：真实模板产物 + 打包修复 + 挂载脚本。"""
    from src.agents.code_generator.godot_templates import build_artifact
    from src.engine.godot.packaging_kit import ensure_release_packaging

    (tmp_path / "scenes").mkdir(parents=True, exist_ok=True)
    scripts = {}
    for kind in ("game_manager", "player", "ui"):
        art = build_artifact(kind, {}, {"id": f"t_{kind}"}, "godot")
        scripts[art["file_path"].removeprefix("res://")] = art["content"]
    if not pause:
        # 摘掉暂停实现，验证 pause 检查真的能抓住缺失
        scripts["scripts/game_manager.gd"] = (
            scripts["scripts/game_manager.gd"]
            .replace("func toggle_pause() -> void:", "func _disabled_toggle_pause() -> void:")
            .replace("key.keycode == KEY_ESCAPE", "key.keycode == KEY_F1")
        )
    for rel, content in scripts.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    (tmp_path / "project.godot").write_text(
        'config_version=5\n\n[application]\n\nrun/main_scene="res://scenes/main.tscn"\n\n'
        '[autoload]\n\nGameManager="*res://scripts/game_manager.gd"\n',
        encoding="utf-8",
    )
    ext = ""
    if attach_scripts:
        ext = (
            '[ext_resource type="Script" path="res://scripts/player/player_controller.gd" id="1"]\n'
            '[ext_resource type="Script" path="res://scripts/game_manager.gd" id="2"]\n\n'
        )
    (tmp_path / "scenes" / "main.tscn").write_text(
        "[gd_scene load_steps=2 format=3]\n\n"
        + ext
        + '[node name="GameScene" type="Node2D"]\n\n'
        '[node name="Player" type="CharacterBody2D" parent="."]\n'
        + ('script = ExtResource("1")\n' if attach_scripts else "")
        + '\n[node name="GameManager" type="Node" parent="."]\n'
        + ('script = ExtResource("2")\n' if attach_scripts else ""),
        encoding="utf-8",
    )
    ensure_release_packaging(str(tmp_path))
    return tmp_path


def test_new_structure_project_passes_baseline(tmp_path):
    """新结构项目（scripts/ 树 + 挂载 + 打包修复）必须全项通过。"""
    from src.engine.godot.baseline_checker import check_project

    _make_new_structure_project(tmp_path)
    result = check_project(str(tmp_path))
    assert result["ok"], f"基线检查失败: {result['failures']}"
    for cid in (
        "script_wiring", "game_flow", "player_input", "player_death",
        "score_loop", "pause", "restart", "sfx_assets", "icon",
        "export_presets", "ext_resources", "main_scene",
    ):
        assert cid in result["passed"], f"{cid} 未通过"


def test_new_structure_static_diorama_fails(tmp_path):
    """节点都在但一个脚本都没挂（静态布景）→ script_wiring 必须抓住。"""
    from src.engine.godot.baseline_checker import check_project

    _make_new_structure_project(tmp_path, attach_scripts=False)
    result = check_project(str(tmp_path))
    assert not result["ok"]
    failed = {f["check"] for f in result["failures"]}
    assert "script_wiring" in failed


def test_new_structure_missing_pause_fails(tmp_path):
    """新结构缺暂停实现 → pause 检查必须抓住（门禁不是橡皮图章）。"""
    from src.engine.godot.baseline_checker import check_project

    _make_new_structure_project(tmp_path, pause=False)
    result = check_project(str(tmp_path))
    assert not result["ok"]
    failed = {f["check"] for f in result["failures"]}
    assert "pause" in failed
