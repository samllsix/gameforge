"""发布打包修复 + 历史项目就地修复测试。

覆盖 packaging_kit.ensure_release_packaging / repair_legacy_project，
以及 scene_builder 的 groups 注入（is_in_group("player") 玩法链前提）。
"""
import json

import pytest

# 复刻 gf_mul1hx2ek7g 的真实 .scene_ir.json（2026-09-28 门禁失败项目）
_LEGACY_SCENE_IR = {
    "project_id": "gf_test_legacy",
    "requirements": "【复古竞技场】放置点击核心循环",
    "scene_ir": {
        "scene_name": "GameScene",
        "genre": "platformer",
        "layout": "linear",
        "difficulty": "easy",
        "camera": {"mode": "2d_side_view", "follow_target": "Player", "background": "sky_blue"},
        "entities": [
            {"name": "Player", "role": "player", "count": 1, "spawn_zone": "left",
             "script": "PlayerController", "color": None, "size": None, "sprite": None,
             "animation": None},
            {"name": "Ground", "role": "ground", "count": 1, "spawn_zone": "bottom",
             "script": None, "color": None, "size": None, "sprite": None, "animation": None},
            {"name": "Platform1", "role": "platform", "count": 1, "spawn_zone": "center",
             "script": None, "color": None, "size": None, "sprite": None, "animation": None},
            {"name": "Platform2", "role": "platform", "count": 1, "spawn_zone": "right",
             "script": None, "color": None, "size": None, "sprite": None, "animation": None},
            {"name": "Coin", "role": "pickup", "count": 3, "spawn_zone": "random",
             "script": "CoinController", "color": None, "size": None, "sprite": None,
             "animation": None},
            {"name": "Enemy", "role": "enemy", "count": 2, "spawn_zone": "right",
             "script": "EnemyController", "color": None, "size": None, "sprite": None,
             "animation": None},
            {"name": "GameManager", "role": "manager", "count": 1, "spawn_zone": "center",
             "script": "GameManager", "color": None, "size": None, "sprite": None,
             "animation": None},
        ],
        "theme": "未命名游戏",
    },
}

# 旧模板残留：$ 硬查找 + game_manager 无 pause/restart
_LEGACY_PLAYER = """## 玩家控制器
extends CharacterBody2D

@export var move_speed: float = 200.0

@onready var _sprite: AnimatedSprite2D = $AnimatedSprite2D

func _physics_process(delta: float) -> void:
	var direction := Input.get_action_strength("move_right") - Input.get_action_strength("move_left")
	velocity.x = direction * move_speed
	move_and_slide()

func take_damage(amount: int = 1) -> void:
	pass
"""

_LEGACY_GAME_MANAGER = """## 游戏管理器（旧版：无暂停/重开）
extends Node

signal score_changed(new_score: int)
signal game_over()
signal game_won()

var _score: int = 0

func add_score(amount: int) -> void:
	_score += amount
	score_changed.emit(_score)

func take_damage(amount: int = 1) -> void:
	game_over.emit()
"""

_LEGACY_UI = """## HUD 管理器（旧版：$ 硬查找）
extends CanvasLayer

@onready var _score_label: Label = $ScoreLabel
@onready var _health_label: Label = $HealthLabel

func _ready() -> void:
	pass
"""

# LLM 生成的混合缩进脚本（gf_mul51lxy2zq 2026-09-28 实测形态）：
# 头部 4 空格 + take_damage 整段 tab —— GDScript 直接 Parse Error
_MIXED_LLM_SCRIPT = (
    "## 玩家控制器\n"
    "extends CharacterBody2D\n"
    "\n"
    "func _physics_process(delta: float) -> void:\n"
    "    move_and_slide()\n"
    "\n"
    "func take_damage(amount: int = 1) -> void:\n"
    "\t# 转交 GameManager\n"
    "\tvar gm := get_tree().root.get_node_or_null(\"GameManager\")\n"
    "\tif gm and gm.has_method(\"take_damage\"):\n"
    "\t\tgm.take_damage(amount)\n"
    "\t\treturn\n"
    "\t_health -= amount\n"
)

# 零脚本挂载的静态布景 tscn（旧项目实测形态）
_LEGACY_TSCN = """[gd_scene load_steps=1 format=3]

[node name="GameScene" type="Node2D"]

[node name="Background" type="ColorRect" parent="."]
color = Color(0.53, 0.81, 0.92, 1.0)
mouse_filter = 2

[node name="Player" type="CharacterBody2D" parent="."]
position = Vector2(-15.0, 0.0)

[node name="Ground" type="StaticBody2D" parent="."]
position = Vector2(-12.0, -3.0)

[node name="Coin1" type="Area2D" parent="."]
position = Vector2(-3.0, 1.0)

[node name="Enemy1" type="CharacterBody2D" parent="."]
position = Vector2(6.0, 0.0)

[node name="GameManager" type="Node" parent="."]
"""

_LEGACY_PROJECT_GODOT = (
    'config_version=5\n\n[application]\n\n'
    'config/name="gf_test_legacy"\n'
    'run/main_scene="res://scenes/main.tscn"\n\n'
    '[autoload]\n\nGameManager="*res://scripts/game_manager.gd"\n'
)


def _fresh_dir(tmp_path):
    """conftest 的 tmp_path 是持久化目录（不清空）——先清掉保证用例确定性。"""
    import shutil

    if tmp_path.exists():
        shutil.rmtree(tmp_path, ignore_errors=True)
    tmp_path.mkdir(parents=True, exist_ok=True)
    return tmp_path


def _make_legacy_project(tmp_path, *, attach_scripts=False):
    """造一个 gf_mul1hx2ek7g 同款坏项目：旧脚本 + 零挂载 + 无打包件 + 无输入映射。"""
    _fresh_dir(tmp_path)
    from src.engine.godot.packaging_kit import repair_legacy_project  # noqa: F401

    (tmp_path / "scenes").mkdir(parents=True, exist_ok=True)
    (tmp_path / "scripts" / "player").mkdir(parents=True, exist_ok=True)
    (tmp_path / "scripts" / "ui").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".scene_ir.json").write_text(
        json.dumps(_LEGACY_SCENE_IR, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "project.godot").write_text(_LEGACY_PROJECT_GODOT, encoding="utf-8")
    (tmp_path / "scripts" / "game_manager.gd").write_text(
        _LEGACY_GAME_MANAGER, encoding="utf-8"
    )
    (tmp_path / "scripts" / "player" / "player_controller.gd").write_text(
        _LEGACY_PLAYER, encoding="utf-8"
    )
    (tmp_path / "scripts" / "ui" / "ui_manager.gd").write_text(
        _LEGACY_UI, encoding="utf-8"
    )
    tscn = _LEGACY_TSCN
    if attach_scripts:
        tscn = tscn.replace(
            '[node name="Player" type="CharacterBody2D" parent="."]\n',
            '[node name="Player" type="CharacterBody2D" parent="."]\n'
            'script = ExtResource("1")\n',
        ).replace(
            "[gd_scene load_steps=1 format=3]",
            '[gd_scene load_steps=2 format=3]\n\n'
            '[ext_resource type="Script" path="res://scripts/player/player_controller.gd" id="1"]',
        )
    (tmp_path / "scenes" / "main.tscn").write_text(tscn, encoding="utf-8")
    return tmp_path


def test_repair_legacy_project_full_repair(tmp_path):
    """旧项目修复后必须全项过基线（ scripts 补齐/升级 + 场景重建 + 输入映射）。"""
    from src.engine.godot.baseline_checker import check_project
    from src.engine.godot.packaging_kit import repair_legacy_project

    _make_legacy_project(tmp_path)
    result = repair_legacy_project(str(tmp_path))

    # coin/enemy 脚本缺失 → 补齐；player/ui/game_manager 旧模板 → 升级
    written = {p.removeprefix("res://") for p in result["scripts_written"]}
    assert "scripts/collectibles/coin_controller.gd" in written
    assert "scripts/enemy/enemy_controller.gd" in written
    upgraded = {p.removeprefix("res://") for p in result["scripts_upgraded"]}
    assert "scripts/player/player_controller.gd" in upgraded
    assert "scripts/ui/ui_manager.gd" in upgraded
    assert "scripts/game_manager.gd" in upgraded
    assert result["scene_rebuilt"] is True
    assert result["input_actions_written"] is True

    # 升级后的脚本不再有 $ 硬查找（注释里提到 $ 无害），game_manager 带 pause/restart
    def _code_only(text: str) -> str:
        return "\n".join(
            line for line in text.splitlines()
            if not line.strip().startswith("#")
        )

    player = (tmp_path / "scripts" / "player" / "player_controller.gd").read_text(encoding="utf-8")
    assert "$" not in _code_only(player)
    gm = (tmp_path / "scripts" / "game_manager.gd").read_text(encoding="utf-8")
    assert "func restart" in gm
    assert "KEY_ESCAPE" in gm

    # 重建的场景：脚本挂载 + groups + 碰撞体 + HUD
    tscn = (tmp_path / "scenes" / "main.tscn").read_text(encoding="utf-8")
    assert "script = ExtResource" in tscn
    assert 'groups=["player"]' in tscn
    assert 'groups=["enemy"]' in tscn
    assert "CollisionShape2D" in tscn
    assert "CanvasLayer" in tscn

    # project.godot 注入输入动作
    cfg = (tmp_path / "project.godot").read_text(encoding="utf-8")
    assert "[input]" in cfg
    assert "move_left" in cfg and "move_right" in cfg and "jump" in cfg
    # Godot 约定：多事件数组续行以 ", " 开头（漏逗号 → project.godot 解析失败）
    assert ", Object(InputEventKey" in cfg

    # 门禁判定：全项通过
    baseline = check_project(str(tmp_path))
    assert baseline["ok"], f"基线检查失败: {baseline['failures']}"


def test_repair_idempotent(tmp_path):
    """第二次修复必须是空操作（幂等）。"""
    from src.engine.godot.packaging_kit import repair_legacy_project

    _make_legacy_project(tmp_path)
    repair_legacy_project(str(tmp_path))
    second = repair_legacy_project(str(tmp_path))
    assert second["scripts_written"] == []
    assert second["scripts_upgraded"] == []
    assert second["scripts_normalized"] == []  # 无 tab 可拉平
    assert second["scene_rebuilt"] is False
    assert second["input_actions_written"] is False


def test_repair_preserves_hand_attached_scene(tmp_path):
    """用户已手工挂载脚本的场景不重建（保守策略）。"""
    from src.engine.godot.packaging_kit import repair_legacy_project

    _make_legacy_project(tmp_path, attach_scripts=True)
    result = repair_legacy_project(str(tmp_path))
    assert result["scene_rebuilt"] is False


def test_repair_skips_without_scene_ir(tmp_path):
    """没有 .scene_ir.json 的目录直接跳过（不误伤非 GameForge 项目）。"""
    from src.engine.godot.packaging_kit import repair_legacy_project

    result = repair_legacy_project(str(tmp_path))
    assert result["skipped"] == "no_scene_ir"


def test_repair_skips_llm_generated_scripts(tmp_path):
    """LLM 生成/手改脚本（无旧模板特征）不被覆盖——但缩进仍会被拉平。"""
    from src.engine.godot.packaging_kit import repair_legacy_project

    _make_legacy_project(tmp_path)
    custom = (tmp_path / "scripts" / "player" / "player_controller.gd")
    custom.write_text(
        "extends CharacterBody2D\n\nfunc _physics_process(delta):\n"
        "\tmove_and_slide()\n",
        encoding="utf-8",
    )
    result = repair_legacy_project(str(tmp_path))
    assert "scripts/player/player_controller.gd" not in result["scripts_upgraded"]
    text = custom.read_text(encoding="utf-8")
    assert "custom" not in text  # 内容未被覆盖
    assert "\t" not in text  # 但 tab 缩进被拉平（GDScript 禁混用）


def test_repair_normalizes_llm_mixed_script(tmp_path):
    """LLM 混合缩进脚本（gf_mul51lxy2zq 实测形态）：不覆盖内容，只拉平 tab。

    这类脚本无旧模板特征（get_node_or_null 无 $、game_manager 有 restart），
    升级逻辑修不到——只有无归属判断的 1c 归一化步骤能救。
    """
    from src.engine.godot.packaging_kit import repair_legacy_project

    _make_legacy_project(tmp_path)
    mixed = (
        tmp_path / "scripts" / "player" / "player_controller.gd"
    )
    mixed.write_text(_MIXED_LLM_SCRIPT, encoding="utf-8")
    result = repair_legacy_project(str(tmp_path))
    assert "scripts/player/player_controller.gd" in result["scripts_normalized"]
    text = mixed.read_text(encoding="utf-8")
    assert "\t" not in text
    # 代码语义完整保留（只改缩进）
    assert "gm.take_damage(amount)" in text
    assert "_health -= amount" in text
    assert "move_and_slide()" in text


def test_scene_builder_injects_groups(tmp_path):
    """player/enemy 角色节点必须带 groups（否则 is_in_group 玩法死链）。"""
    from src.engine.godot.scene_builder import GodotSceneBuilder

    scene_desc = {
        "scene_name": "GameScene",
        "camera": {"mode": "2d_side_view"},
        "game_objects": [
            {"name": "Player", "type": "CharacterBody2D", "role": "player",
             "position": [0, 0, 0], "script": "PlayerController"},
            {"name": "Enemy1", "type": "CharacterBody2D", "role": "enemy",
             "position": [3, 0, 0], "script": "EnemyController"},
            {"name": "Ground", "type": "StaticBody2D", "role": "ground",
             "position": [0, -3, 0]},
        ],
    }
    tscn = GodotSceneBuilder(godot_version=4).build_tscn(scene_desc)
    assert '[node name="Player" type="CharacterBody2D" parent="." groups=["player"]]' in tscn
    assert '[node name="Enemy1" type="CharacterBody2D" parent="." groups=["enemy"]]' in tscn
    # 无组角色保持干净节点头
    assert '[node name="Ground" type="StaticBody2D" parent="."]' in tscn


def test_ensure_release_packaging_creates_artifacts(tmp_path):
    """打包件补齐：预设/图标/音效/import 桩。"""
    from src.engine.godot.packaging_kit import ensure_release_packaging

    _fresh_dir(tmp_path)
    result = ensure_release_packaging(str(tmp_path))
    assert (tmp_path / "export_presets.cfg").is_file()
    assert (tmp_path / "icon.png").is_file()
    assert len(list((tmp_path / "assets" / "sfx").glob("*.wav"))) >= 4
    assert result["presets_written"] is True


def test_ensure_packaging_aligns_dangling_config_icon(tmp_path):
    """config/icon 指向缺失的 icon.svg 时改指 icon.png。

    模板默认写 res://icon.svg，但打包件只产 icon.png → 运行时
    "ERROR: Error opening file 'res://icon.svg'"（2026-09-28 CDP 实测捕获），
    破坏门禁"冒烟无 ERROR"不变量。
    """
    from src.engine.godot.packaging_kit import ensure_release_packaging

    _fresh_dir(tmp_path)
    (tmp_path / "project.godot").write_text(
        'config_version=5\n\n[application]\n\nconfig/name="x"\n'
        'config/icon="res://icon.svg"\n',
        encoding="utf-8",
    )
    result = ensure_release_packaging(str(tmp_path))
    assert result["config_icon_fixed"] is True
    cfg = (tmp_path / "project.godot").read_text(encoding="utf-8")
    assert 'config/icon="res://icon.png"' in cfg
    assert (tmp_path / "icon.png").is_file()


def test_ensure_packaging_keeps_valid_custom_icon(tmp_path):
    """已存在的图标引用（用户自定义）不被改写。"""
    from src.engine.godot.packaging_kit import ensure_release_packaging

    _fresh_dir(tmp_path)
    (tmp_path / "myicon.png").write_bytes(b"\x89PNG fake")
    (tmp_path / "project.godot").write_text(
        'config_version=5\n\n[application]\n\nconfig/name="x"\n'
        'config/icon="res://myicon.png"\n',
        encoding="utf-8",
    )
    result = ensure_release_packaging(str(tmp_path))
    assert result["config_icon_fixed"] is False
    cfg = (tmp_path / "project.godot").read_text(encoding="utf-8")
    assert 'config/icon="res://myicon.png"' in cfg
