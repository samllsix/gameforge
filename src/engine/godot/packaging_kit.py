"""GameForge - 发布打包修复（Release Packaging Kit）

发布门禁的基线检查要求项目带齐上线件：export_presets.cfg（Web+Windows）、
icon.png、assets/sfx/ 下 ≥4 个 wav。这些早期由 scene_to_godot.write_project
铺设，但现行流水线（code_generator 路径）不产它们——门禁因此对每个新项目
必失败（2026-09-28 实测：gf_mul1hx2ek7g 导出 502 stage=baseline，12 项失败）。

本模块把这些**确定性**产物补全，全部幂等（已存在则跳过，保留用户自定义）：
- export_presets.cfg：export_kit.EXPORT_PRESETS_CFG（Web + Windows Desktop）
- icon.png：PIL 像素风兜底图标（与 scene_to_godot 的兜底一致）
- assets/sfx/*.wav：sfx_forge 程序化 8-bit 合成（jump/coin/death/click/bgm，
  零 AI 成本、零网络）
- *.wav.import 桩：避免裸 wav 触发 Godot "No loader found"

调用点：导出门禁在基线检查前跑一次（同时修复历史项目与未来项目）。
任何单步失败只记 warning 不抛异常——缺什么由基线检查如实报告。
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List

import structlog

logger = structlog.get_logger()

# 兜底图标：128x128 像素风方块（与 scene_to_godot.write_project 的兜底一致，
# 保证 project.godot 的 config/icon 引用不落空）
_ICON_SIZE = 128
_ICON_BG = (46, 26, 90, 255)
_ICON_FG = (240, 200, 80, 255)

# 基线检查要求的最少 wav 数（与 baseline_checker.sfx_assets 一致）
MIN_SFX_WAV = 4


def _write_icon(icon_path: str) -> bool:
    """PIL 生成像素风兜底图标。返回是否成功。"""
    try:
        from PIL import Image
    except Exception as e:  # noqa: BLE001
        logger.warning("packaging_kit.pillow_missing", error=str(e))
        return False
    try:
        img = Image.new("RGBA", (_ICON_SIZE, _ICON_SIZE), _ICON_BG)
        for x in range(24, 104):
            for y in range(24, 104):
                if (x // 8 + y // 8) % 2 == 0:
                    img.putpixel((x, y), _ICON_FG)
        img.save(icon_path)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("packaging_kit.icon_failed", error=str(e))
        return False


def _ensure_config_icon(project_path: str) -> bool:
    """project.godot 的 config/icon 指向不存在文件时，改指实际存在的 icon.png。

    `_generate_project_godot` 模板默认写 `config/icon="res://icon.svg"`，但
    打包件只产 icon.png（基线检查要求的也是 icon.png）→ 运行时抛
    "ERROR: Error opening file 'res://icon.svg'"，破坏门禁"冒烟无 ERROR"不变量。
    仅在该引用确实失效、且 icon.png 存在时改写；用户自定义且文件存在的图标不动。
    """
    cfg = os.path.join(project_path, "project.godot")
    if not os.path.isfile(cfg):
        return False
    try:
        with open(cfg, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    m = re.search(r'^config/icon="res://([^"]+)"', text, re.MULTILINE)
    if not m:
        return False
    referenced = m.group(1)
    if os.path.isfile(os.path.join(project_path, referenced)):
        return False  # 引用有效
    if not os.path.isfile(os.path.join(project_path, "icon.png")):
        return False  # 无替代品可用
    fixed = text.replace(
        f'config/icon="res://{referenced}"', 'config/icon="res://icon.png"', 1
    )
    ok = _write_text(cfg, fixed)
    if ok:
        logger.info(
            "packaging_kit.config_icon_aligned", referenced=referenced, to="icon.png"
        )
    return ok


def _write_import_stubs(project_path: str) -> int:
    """为 assets/sfx/*.wav 写最小 .import 桩（缺桩的裸 wav 会 No loader found）。

    完整 uid/dest 仍由 `godot --headless --import` 补全，桩只声明导入类型。
    返回写入的桩数量。
    """
    sfx_dir = os.path.join(project_path, "assets", "sfx")
    if not os.path.isdir(sfx_dir):
        return 0
    written = 0
    for name in os.listdir(sfx_dir):
        if not name.endswith(".wav"):
            continue
        imp_path = os.path.join(sfx_dir, name + ".import")
        if os.path.isfile(imp_path):
            continue
        src = "res://assets/sfx/" + name
        try:
            with open(imp_path, "w", encoding="utf-8") as f:
                f.write(
                    "[remap]\n\n"
                    'importer="wav"\n'
                    'type="AudioStreamWAV"\n\n'
                    "[deps]\n\n"
                    f'source_file="{src}"\n\n'
                    "[params]\n\n"
                    "force/mono=false\n"
                    "force/max_rate=false\n"
                    "force/max_rate_hz=44100\n"
                    "compress/mode=0\n"
                    "compress/quality=0.5\n"
                    "loop_mode=0\n"
                    "loop_start=0\n"
                    "loop_end=-1\n"
                )
            written += 1
        except OSError:
            pass
    return written


def ensure_release_packaging(project_path: str) -> Dict[str, Any]:
    """补全发布上线件（export_presets.cfg / icon.png / sfx / import 桩）。

    幂等：已存在的文件一律跳过。返回本次实际写入的摘要，
    供日志与测试断言（不用于门禁判定——缺什么以基线检查为准）。
    """
    result: Dict[str, Any] = {
        "presets_written": False,
        "icon_written": False,
        "config_icon_fixed": False,
        "sfx_written": [],
        "import_stubs": 0,
    }

    # 1) 导出预设（Web + Windows Desktop）
    presets = os.path.join(project_path, "export_presets.cfg")
    if not os.path.isfile(presets):
        try:
            from src.engine.godot.export_kit import write_export_presets

            write_export_presets(project_path)
            result["presets_written"] = True
        except Exception as e:  # noqa: BLE001
            logger.warning("packaging_kit.presets_failed", error=str(e))

    # 2) 游戏图标
    icon_path = os.path.join(project_path, "icon.png")
    if not os.path.isfile(icon_path):
        result["icon_written"] = _write_icon(icon_path)

    # 2b) 校准 project.godot 的 config/icon 引用（模板默认指 icon.svg，但打包件
    #     只产 icon.png → 运行时 "ERROR: Error opening file 'res://icon.svg'")
    result["config_icon_fixed"] = _ensure_config_icon(project_path)

    # 3) 8-bit 音效（少于 MIN_SFX_WAV 个 wav 才合成；sfx_forge 自身幂等）
    sfx_dir = os.path.join(project_path, "assets", "sfx")
    wavs: List[str] = []
    if os.path.isdir(sfx_dir):
        wavs = [f for f in os.listdir(sfx_dir) if f.endswith(".wav")]
    if len(wavs) < MIN_SFX_WAV:
        try:
            from src.engine.godot.sfx_forge import write_sfx

            written = write_sfx(project_path)
            result["sfx_written"] = sorted(written.keys())
        except Exception as e:  # noqa: BLE001
            logger.warning("packaging_kit.sfx_failed", error=str(e))

    # 4) wav 的 .import 桩
    result["import_stubs"] = _write_import_stubs(project_path)

    # 5) 音效消费端：SFX autoload + 向 scripts 注入 SFX.play（新结构路径）
    try:
        from src.engine.godot.scene_asset_wiring import ensure_audio_consumption

        ensure_audio_consumption(project_path)
        result["audio_wired"] = True
    except Exception as e:  # noqa: BLE001
        logger.warning("packaging_kit.audio_wiring_failed", error=str(e))

    if any(v for k, v in result.items() if k not in ("import_stubs",)):
        logger.info("packaging_kit.ensured", **result)
    return result


# ---------------------------------------------------------------------------
# 历史项目就地修复（repair_legacy_project）
# ---------------------------------------------------------------------------

# 旧模板特征：GDScript 里 `= $Node` 硬查找（场景缺该节点时 Godot 向 stderr
# 打 ERROR:，runtime_smoke 判不可运行 → 冒烟阶段门禁失败）
_LEGACY_DOLLAR_LOOKUP = re.compile(r"=\s*\$[A-Za-z_]")

# 旧 game_manager 缺 pause/restart（基线检查 pause/restart 两项必失败）
_GM_MODERN_MARKER = "func restart"

# 模板玩家需要的输入动作（缺了 Input.get_action_strength 运行时报错且不可玩）
_DEFAULT_INPUT_ACTIONS: Dict[str, list] = {
    "move_left": [65, 4194319],   # A / Left
    "move_right": [68, 4194321],  # D / Right
    "jump": [32],                 # Space
}


def _is_legacy_template(kind: str, content: str) -> bool:
    """判断已有脚本是否"确定是旧模板"（可安全覆盖升级）。

    只覆盖能 100% 归因为旧模板的文件；LLM 生成/用户手改的脚本不动。
    """
    if kind == "game_manager":
        return _GM_MODERN_MARKER not in content
    return bool(_LEGACY_DOLLAR_LOOKUP.search(content))


def _write_text(path: str, text: str) -> bool:
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return True
    except OSError as e:
        logger.warning("packaging_kit.write_failed", path=path, error=str(e))
        return False


def _ensure_input_actions(project_path: str) -> bool:
    """project.godot 缺 [input] 时注入模板所需输入动作。返回是否写入。"""
    cfg = os.path.join(project_path, "project.godot")
    if not os.path.isfile(cfg):
        return False
    try:
        with open(cfg, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    if "[input]" in text:
        return False
    lines = ["", "[input]", ""]
    for action, keycodes in _DEFAULT_INPUT_ACTIONS.items():
        event_lines: List[str] = []
        for kc in keycodes:
            # Godot 约定：多事件数组续行以 ", " 开头（漏逗号 → project.godot
            # 解析失败 "Expected ','"，整个项目加载不了）
            prefix = ", " if event_lines else ""
            event_lines.append(
                prefix
                + 'Object(InputEventKey,"resource_local_to_scene":false,"resource_name":"",'
                '"device":-1,"window_id":0,"alt_pressed":false,"shift_pressed":false,'
                '"ctrl_pressed":false,"meta_pressed":false,"pressed":false,"keycode":0,'
                f'"physical_keycode":{kc},"key_label":0,"unicode":0,"echo":false,'
                '"script":null)'
            )
        lines.append(f"{action}={{")
        lines.append('  "deadzone": 0.5,')
        lines.append('  "events": [')
        lines.extend(event_lines)
        lines.append("  ]")
        lines.append("}")
    lines.append("")
    if not text.endswith("\n"):
        text += "\n"
    return _write_text(cfg, text + "\n".join(lines))


def _normalize_project_scripts(project_path: str) -> List[str]:
    """把项目内全部 .gd 的行首 tab 拉平为 4 空格。返回改动文件列表。

    覆盖 scripts/ autoload/ 等一切位置——LLM 生成物不匹配旧模板特征，
    只有"见 tab 就拉平"这种无归属判断的策略才能修到（gf_mul51lxy2zq
    实测：take_damage 整段 tab，升级逻辑因 `get_node_or_null` 无 $
    特征而跳过）。跳过 .godot/.gameforge 等构建缓存目录。
    """
    from src.engine.godot.gdscript_style import normalize_indentation

    skip_dirs = {".godot", ".gameforge", "__pycache__", ".git"}
    changed_files: List[str] = []
    for root, dirs, files in os.walk(project_path):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for fname in files:
            if not fname.endswith(".gd"):
                continue
            full = os.path.join(root, fname)
            try:
                with open(full, "r", encoding="utf-8") as f:
                    content = f.read()
            except OSError:
                continue
            new_content, changed = normalize_indentation(content)
            if changed and _write_text(full, new_content):
                rel = os.path.relpath(full, project_path).replace(os.sep, "/")
                changed_files.append(rel)
    if changed_files:
        logger.info(
            "packaging_kit.scripts_normalized",
            project=project_path,
            files=changed_files,
        )
    return changed_files


def repair_legacy_project(project_path: str) -> Dict[str, Any]:
    """就地修复历史/半成品项目，使其能过发布门禁并可玩。

    针对 2026-09 期一/期二重构前生成的旧项目（实测 gf_mul1hx2ek7g）：
    1. 脚本补齐/升级：scene_ir 声明了脚本但文件缺失 → 按当前模板生成；
       已存在但可 100% 归因为旧模板（$ 硬查找 / game_manager 无 restart）
       → 覆盖升级；其余脚本不动
    1c. 缩进归一化：项目内全部 .gd 的行首 tab 拉平为 4 空格
        （LLM 生成物常见 tab/space 混用，GDScript 直接 Parse Error）
    2. 场景重建：main.tscn 零脚本挂载（静态布景）→ 按 scene_ir 确定性重建
       （布局/配色与旧版逐点一致，新增挂载 + 碰撞体 + groups + HUD 层）
    3. 输入映射：project.godot 缺 [input] → 注入 move_left/move_right/jump
    4. ensure_release_packaging：预设/图标/音效

    保守策略：tscn 已有 script 挂载就不重建（不覆盖用户手工场景）。
    任何单步失败只记 warning 不抛——缺什么由基线检查如实报告。
    """
    result: Dict[str, Any] = {
        "skipped": None,
        "scripts_written": [],
        "scripts_upgraded": [],
        "scripts_normalized": [],
        "scene_rebuilt": False,
        "input_actions_written": False,
        "packaging": {},
    }

    ir_path = os.path.join(project_path, ".scene_ir.json")
    if not os.path.isfile(ir_path):
        result["skipped"] = "no_scene_ir"
        return result

    try:
        import json

        from src.agents.scene_ir import SceneIR

        with open(ir_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        ir = SceneIR.model_validate(data.get("scene_ir") or data)
    except Exception as e:  # noqa: BLE001
        result["skipped"] = f"scene_ir_unreadable: {e}"
        return result

    # 1) 脚本补齐：scene_ir 声明了脚本但文件缺失 → 按当前模板生成
    from src.agents.code_generator.godot_templates import (
        build_artifact,
        resolve_script_kind,
        supported_kinds,
        template_file_path,
    )

    for entity in ir.entities:
        if not entity.script:
            continue
        kind = resolve_script_kind(str(entity.script))
        if not kind:
            continue
        res_path = template_file_path(kind)
        if not res_path:
            continue
        full = os.path.join(project_path, res_path.removeprefix("res://"))
        if os.path.isfile(full):
            continue
        art = build_artifact(kind, {}, {"id": f"repair_{kind}"})
        if art and _write_text(full, art["content"]):
            result["scripts_written"].append(res_path)

    # autoload 引用缺失兜底：project.godot 注册了 GameManager 但文件不在
    gm_res = template_file_path("game_manager")
    gm_full = os.path.join(project_path, gm_res.removeprefix("res://")) if gm_res else ""
    if gm_res and not os.path.isfile(gm_full):
        art = build_artifact("game_manager", {}, {"id": "repair_game_manager"})
        if art and _write_text(gm_full, art["content"]):
            result["scripts_written"].append(gm_res)

    # 1b) 脚本升级：磁盘上已存在的注册表脚本（含 scene_ir 未声明的，如
    # ui_manager.gd 来自 task_plan 而非场景实体），可 100% 归因旧模板才覆盖
    kind_by_rel: Dict[str, str] = {}
    for kind in supported_kinds():
        res = template_file_path(kind)
        if res:
            kind_by_rel[res.removeprefix("res://")] = kind
    handled = {p.removeprefix("res://") for p in result["scripts_written"]}
    scripts_root = os.path.join(project_path, "scripts")
    for root, _dirs, files in os.walk(scripts_root):
        for fname in files:
            if not fname.endswith(".gd"):
                continue
            full = os.path.join(root, fname)
            rel = os.path.relpath(full, project_path).replace(os.sep, "/")
            if rel in handled:
                continue
            kind = kind_by_rel.get(rel)
            if not kind:
                continue  # 非注册表脚本（LLM 生成/手改）不动
            try:
                with open(full, "r", encoding="utf-8") as f:
                    content = f.read()
            except OSError:
                continue
            if not _is_legacy_template(kind, content):
                continue
            art = build_artifact(kind, {}, {"id": f"repair_{kind}"})
            if art and _write_text(full, art["content"]):
                result["scripts_upgraded"].append("res://" + rel)

    # 1c) 缩进归一化：LLM 生成的脚本可能 tab/space 混用（GDScript 直接
    # Parse Error，冒烟阶段才暴露，且不匹配旧模板特征、上面的升级逻辑
    # 修不到）——不判断归属，项目内全部 .gd 一律拉平为 4 空格
    result["scripts_normalized"] = _normalize_project_scripts(project_path)

    # 2) 场景重建（仅当零脚本挂载——不覆盖用户手工场景）
    tscn_path = os.path.join(project_path, "scenes", "main.tscn")
    try:
        with open(tscn_path, "r", encoding="utf-8") as f:
            tscn_text = f.read()
    except OSError:
        tscn_text = ""
    if "script = ExtResource" not in tscn_text:
        try:
            from src.agents.scene_ir_to_desc import ir_to_scene_description
            from src.engine.godot.scene_builder import GodotSceneBuilder, ensure_hud_layer

            scene_desc = ir_to_scene_description(ir)
            new_tscn = GodotSceneBuilder(godot_version=4).build_tscn(scene_desc)
            ui_res = template_file_path("ui")
            if ui_res and os.path.isfile(
                os.path.join(project_path, ui_res.removeprefix("res://"))
            ):
                new_tscn = ensure_hud_layer(new_tscn, ui_res)
            if _write_text(tscn_path, new_tscn):
                result["scene_rebuilt"] = True
        except Exception as e:  # noqa: BLE001
            logger.warning("packaging_kit.scene_rebuild_failed", error=str(e))

    # 3) 输入映射
    result["input_actions_written"] = _ensure_input_actions(project_path)

    # 4) 打包件
    result["packaging"] = ensure_release_packaging(project_path)

    logger.info("packaging_kit.repaired", project=project_path, **{
        k: v for k, v in result.items() if k != "packaging"
    })
    return result
