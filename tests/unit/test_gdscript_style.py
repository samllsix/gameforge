"""GDScript 缩进归一化测试（gdscript_style + sandbox 写入闸）。

背景（2026-09-28 实测 gf_mul51lxy2zq）：GDScript 禁止同一文件混用
tab/space 缩进，一旦混用直接 Parse Error、整文件加载失败。LLM 生成的
player_controller.gd 头部 4 空格、take_damage 整段 tab → 场景挂载链
全断、发布门禁 502。归一化在 sandbox.modify（agent 产物总闸）拦截，
脏代码到不了磁盘。
"""
from pathlib import Path

# 复刻 gf_mul51lxy2zq 实测形态：头部干净 + take_damage 整段 tab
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


class TestNormalizeIndentation:
    def test_mixed_script_normalized(self):
        """gf_mul51lxy2zq 实测形态：tab 段拉平为 4 空格，代码语义不变。"""
        from src.engine.godot.gdscript_style import normalize_indentation

        out, changed = normalize_indentation(_MIXED_LLM_SCRIPT)
        assert changed is True
        assert "\t" not in out
        assert "func take_damage(amount: int = 1) -> void:\n" in out
        assert "    # 转交 GameManager\n" in out
        assert "    var gm := get_tree().root.get_node_or_null(\"GameManager\")\n" in out
        assert "        gm.take_damage(amount)\n" in out
        assert "        return\n" in out
        assert "    _health -= amount\n" in out
        # 行数不变（只改缩进，不增删行）
        assert out.count("\n") == _MIXED_LLM_SCRIPT.count("\n")

    def test_all_tab_file_becomes_all_space(self):
        """全 tab 文件（本身合法）也拉平——与项目 4 空格约定一致。"""
        from src.engine.godot.gdscript_style import normalize_indentation

        out, changed = normalize_indentation("extends Node\n\nfunc f():\n\tpass\n")
        assert changed is True
        assert out == "extends Node\n\nfunc f():\n    pass\n"

    def test_all_space_unchanged(self):
        from src.engine.godot.gdscript_style import normalize_indentation

        src = "extends Node\n\nfunc f():\n    pass\n"
        out, changed = normalize_indentation(src)
        assert changed is False
        assert out == src

    def test_no_tab_at_all_short_circuit(self):
        from src.engine.godot.gdscript_style import normalize_indentation

        out, changed = normalize_indentation("extends Node\n")
        assert changed is False
        assert out == "extends Node\n"

    def test_inline_tabs_inside_strings_untouched(self):
        """行内/字符串里的 tab 不动——只转换行首缩进。"""
        from src.engine.godot.gdscript_style import normalize_indentation

        src = 'var s = "a\tb"\nfunc f():\n\tprint(s)\n'
        out, changed = normalize_indentation(src)
        assert changed is True
        assert '"a\tb"' in out  # 字符串内 tab 原样
        assert "\n    print(s)\n" in out  # 行首 tab 拉平

    def test_crlf_preserved(self):
        from src.engine.godot.gdscript_style import normalize_indentation

        src = "extends Node\r\n\r\nfunc f():\r\n\tpass\r\n"
        out, changed = normalize_indentation(src)
        assert changed is True
        assert out == "extends Node\r\n\r\nfunc f():\r\n    pass\r\n"

    def test_blank_line_with_tabs_normalized(self):
        from src.engine.godot.gdscript_style import normalize_indentation

        out, changed = normalize_indentation("func f():\n\t\n\tpass\n")
        assert changed is True
        assert "\t" not in out


class TestHasMixedIndentation:
    def test_detects_real_mixed(self):
        from src.engine.godot.gdscript_style import has_mixed_indentation

        assert has_mixed_indentation(_MIXED_LLM_SCRIPT) is True

    def test_pure_space_not_mixed(self):
        from src.engine.godot.gdscript_style import has_mixed_indentation

        assert has_mixed_indentation("func f():\n    pass\n") is False

    def test_pure_tab_not_mixed(self):
        """全 tab 是合法 GDScript，不算 mixed。"""
        from src.engine.godot.gdscript_style import has_mixed_indentation

        assert has_mixed_indentation("func f():\n\tpass\n") is False

    def test_space_then_tab_same_line_is_mixed(self):
        from src.engine.godot.gdscript_style import has_mixed_indentation

        assert has_mixed_indentation("func f():\n \tpass\n") is True


class TestSandboxModifyNormalization:
    """sandbox.modify 是 agent 产物落盘总闸——.gd 必须归一化后才写。"""

    def _controller(self, tmp_path, monkeypatch):
        import shutil

        # conftest 的 tmp_path 是持久化目录（不清空）——先清残留保证确定性
        for sub in ("projects", "workspace"):
            stale = tmp_path / sub
            if stale.exists():
                shutil.rmtree(stale, ignore_errors=True)
        # monkeypatch 设置env，用例结束后自动恢复（不污染后续用例）
        monkeypatch.setenv("GAMEFORGE_PROJECTS_ROOT", str(tmp_path / "projects"))
        from src.sandbox.controller import SandboxController

        main = tmp_path / "projects" / "proj_norm"
        (main / "scripts").mkdir(parents=True)
        sb = SandboxController(
            {"sandbox": {"workspace_root": str(tmp_path / "workspace")}}
        )
        task = sb.create("proj_norm", role="code_agent")
        return sb, task

    def test_modify_normalizes_gdscript(self, tmp_path, monkeypatch):
        sb, task = self._controller(tmp_path, monkeypatch)
        sb.modify(task, "scripts/player/player_controller.gd", _MIXED_LLM_SCRIPT)
        written = (
            Path(task["task_dir"]) / "scripts" / "player" / "player_controller.gd"
        ).read_text(encoding="utf-8")
        assert "\t" not in written
        assert "    # 转交 GameManager\n" in written

    def test_modify_leaves_non_gdscript_alone(self, tmp_path, monkeypatch):
        sb, task = self._controller(tmp_path, monkeypatch)
        dirty_tscn = "[node name=\"A\"]\n\tposition = Vector2(0, 0)\n"
        sb.modify(task, "scenes/main.tscn", dirty_tscn)
        written = (Path(task["task_dir"]) / "scenes" / "main.tscn").read_text(
            encoding="utf-8"
        )
        assert written == dirty_tscn  # tscn 不在归一化范围
