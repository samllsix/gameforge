"""project_generator 输入映射格式测试。

2026-09-28 实测：多事件 action 的 events 数组漏写续行逗号，
Godot 解析 project.godot 报 "Expected ','"（error code 43），
冒烟阶段直接判不可运行 → 发布门禁失败。
"""


def test_multi_event_input_action_uses_leading_comma():
    """多事件 action：续行必须以 ", " 开头（Godot 数组分隔约定）。"""
    from src.engine.godot.project_generator import GodotProjectGenerator

    gdm = {
        "input_map": {
            "move_left": {"events": [{"key": "A"}, {"key": "Left"}]},
            "jump": {"key": "Space"},
        }
    }
    text = GodotProjectGenerator()._generate_project_godot("TestGame", gdm)
    assert "[input]" in text
    # 多事件：第一个 Object 无前缀，第二个以 ", " 开头
    assert 'Object(InputEventKey' in text
    assert ", Object(InputEventKey" in text
    assert '"physical_keycode":65' in text    # A
    assert '"physical_keycode":4194319' in text  # Left
    # 单事件不需要逗号
    assert '"physical_keycode":32' in text    # Space


def test_single_event_input_action_has_no_leading_comma():
    """单事件 action 不允许出现续行逗号（会变成语法错误）。"""
    from src.engine.godot.project_generator import GodotProjectGenerator

    gdm = {"input_map": {"jump": {"events": [{"key": "Space"}]}}}
    text = GodotProjectGenerator()._generate_project_godot("TestGame", gdm)
    assert ", Object(InputEventKey" not in text
    assert "Object(InputEventKey" in text
