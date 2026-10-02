"""GameForge - 机械验收门禁（Baseline Checker）

对生成的 Godot 项目做**确定性**检查（不依赖 LLM 自觉），
对应 genre_specs.UNIVERSAL_BASELINE 的基本功能底线：

- 场景结构与上线件（GameFlow/开始/暂停/结束面板）
- 玩家输入控制（而非演示自动玩）
- 计分系统闭环（pickup → game_flow → HUD）
- 音效/图标/导出预设齐备
- .tscn 引用的所有 ExtResource 在磁盘上真实存在（防缺文件）
- 场景真实挂载了脚本（防"静态布景"：节点都在但一个脚本都没挂）

结构双模兼容（2026-09-28 重构）：流水线经历过一次换代——
老结构（scene_to_godot.write_project）：addons/gameforge/runtime/{game_flow,player,pickup}.gd
+ main.tscn 内 GameFlow/三面板节点；
新结构（code_generator）：scripts/ 下 game_manager.gd / player/player_controller.gd /
ui/ui_manager.gd 等，脚本经 ext_resource 挂进 main.tscn。
两类项目的基线判定不同——本检查器对每条基线按「老模式 OR 新模式」接受，
任一模式满足即过，防止门禁因文件路径换代而全额误判。

失败项结构化返回，供发布门禁与 workflow 的修复回路消费。
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List

import structlog

logger = structlog.get_logger()

# 新结构：玩家输入 API 任一出现即认可（老 Input.get_axis / 新 get_action_strength 均可）
_INPUT_APIS = ("Input.get_axis(", "Input.get_action_strength(", "Input.is_action_pressed(")


def _read(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _read_scripts_tree(project_path: str) -> str:
    """拼接新结构 scripts/ 下全部 .gd（含子目录），作为"新代码体"做语义检查。"""
    scripts_dir = os.path.join(project_path, "scripts")
    if not os.path.isdir(scripts_dir):
        return ""
    chunks: List[str] = []
    for root, _dirs, files in os.walk(scripts_dir):
        for name in sorted(files):
            if name.endswith(".gd"):
                chunks.append(_read(os.path.join(root, name)))
    return "\n".join(chunks)


def check_project(project_path: str) -> Dict[str, Any]:
    """对项目执行基线检查。返回 {ok, passed, failures}。"""
    tscn_path = os.path.join(project_path, "scenes", "main.tscn")
    tscn = _read(tscn_path)
    pg = _read(os.path.join(project_path, "project.godot"))
    sfx_dir = os.path.join(project_path, "assets", "sfx")

    # 老结构运行时三件套（addons/gameforge/runtime/）
    gf = _read(os.path.join(project_path, "addons", "gameforge", "runtime", "game_flow.gd"))
    player = _read(os.path.join(project_path, "addons", "gameforge", "runtime", "player.gd"))
    pickup = _read(os.path.join(project_path, "addons", "gameforge", "runtime", "pickup.gd"))
    old_scaffold = bool(gf or player or pickup)

    # 新结构代码体（scripts/ 全树）
    new_code = _read_scripts_tree(project_path)
    new_scaffold = bool(new_code)

    checks: List[Dict[str, Any]] = []

    def _check(cid: str, desc: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": cid, "desc": desc, "ok": bool(ok), "detail": detail})

    # 1. 场景存在
    _check("scene_exists", "主场景文件存在", bool(tscn), tscn_path)

    # 2. 主场景注册
    _check("main_scene", "project.godot 注册主场景", 'run/main_scene="res://scenes/main.tscn"' in pg)

    # 3. 脚本真实挂载（防静态布景：节点都在但一个脚本都没挂，游戏不可能玩起来）
    script_refs = re.findall(r'\[ext_resource type="Script" path="([^"]+)"', tscn)
    _check(
        "script_wiring",
        "主场景挂载了脚本（至少 1 个 Script 引用）",
        bool(script_refs),
        ",".join(script_refs[:3]),
    )

    # 4. 上线件结构：老模式要 GameFlow 节点 + 三面板 + 重开按钮；
    #    新模式要 game_manager 流程中枢（game_over/game_won 信号）。
    has_flow_nodes = (
        'name="GameFlow"' in tscn
        and all(f'name="{p}"' in tscn for p in ("BootPanel", "PausePanel", "OverPanel"))
        and "RestartBtn" in tscn
    )
    has_flow_code = "game_over" in new_code and "game_won" in new_code
    _check(
        "game_flow",
        "游戏流程层（开始/结束/重开）",
        has_flow_nodes or has_flow_code,
        "老 scaffold 节点" if has_flow_nodes else ("game_manager 流程信号" if has_flow_code else ""),
    )

    # 5. 玩家输入控制（基线：不允许纯演示自动玩）
    input_old = bool(re.search(r"Input\.get_axis\(", player)) and "ui_accept" in player
    input_new = any(api in new_code for api in _INPUT_APIS)
    _check("player_input", "玩家输入控制（方向轴 + 动作键）", input_old or input_new)

    # 6. 死亡判定（坠出/触敌/health 归零）
    death_old = "fall_limit" in player and 'begins_with("Enemy")' in player
    death_new = any(k in new_code for k in ("take_damage", "died", "game_over", "fall_limit"))
    _check("player_death", "死亡判定（坠出/触敌/血量）", death_old or death_new)

    # 7. 计分闭环：老模式 pickup→game_flow→HUD；新模式 game_manager.add_score
    #    + score_changed 信号被 UI 消费。
    score_old = "add_score" in pickup and "add_score" in gf and "SCORE" in gf
    score_new = "add_score" in new_code and "score_changed" in new_code
    _check(
        "score_loop",
        "计分闭环（pickup → game_flow.add_score → HUD）",
        score_old or score_new,
        "老 scaffold" if score_old else ("game_manager.add_score + score_changed" if score_new else ""),
    )

    # 8. 暂停与恢复（Esc）
    pause_old = "toggle_pause" in gf and "KEY_ESCAPE" in gf
    pause_new = "toggle_pause" in new_code and "KEY_ESCAPE" in new_code
    _check("pause", "暂停与恢复（Esc）", pause_old or pause_new)

    # 9. 重开（老模式 RestartBtn + _on_restart_pressed；新模式 restart 函数）
    restart_old = "RestartBtn" in tscn and "_on_restart_pressed" in tscn
    restart_new = bool(re.search(r"func\s+restart\b", new_code))
    _check("restart", "重开机制", restart_old or restart_new)

    # 10. 音效资产
    sfx = [f for f in (os.listdir(sfx_dir) if os.path.isdir(sfx_dir) else []) if f.endswith(".wav")]
    _check("sfx_assets", "8-bit 音效（≥4 个 wav）", len(sfx) >= 4, ",".join(sorted(sfx)))

    # 11. 图标与导出预设
    _check("icon", "游戏图标", os.path.isfile(os.path.join(project_path, "icon.png")))
    presets = _read(os.path.join(project_path, "export_presets.cfg"))
    _check("export_presets", "导出预设（Web+Windows）", 'platform="Web"' in presets and 'platform="Windows Desktop"' in presets)

    # 12. .tscn 的 ExtResource 全部真实存在（防缺文件上线）
    missing: List[str] = []
    for m in re.finditer(r'\[ext_resource type="[^"]+" path="([^"]+)"', tscn):
        rel = m.group(1)
        if rel.startswith("res://"):
            disk = os.path.join(project_path, rel[len("res://"):].replace("/", os.sep))
            if not os.path.isfile(disk):
                missing.append(rel)
    _check("ext_resources", "场景引用的脚本/纹理全部存在", not missing, ",".join(missing[:3]))

    # 13. 资源「消费端」正向检查：磁盘上已有生成贴图，.tscn 却 0 条 Texture2D
    #     → 资源空转（2026-09-25 起生产路径回归的静默失败形态）。
    #     无 gen 贴图（离线/stub/未开生图）时不误杀。
    gen_dir = os.path.join(project_path, "assets", "gen")
    gen_pngs = [
        f for f in (os.listdir(gen_dir) if os.path.isdir(gen_dir) else [])
        if f.lower().endswith(".png")
    ]
    tex_ref_count = len(re.findall(r'\[ext_resource type="Texture2D"', tscn))
    _check(
        "texture_consumption",
        "生成贴图已绑定进场景（防资源空转）",
        (not gen_pngs) or tex_ref_count > 0,
        f"gen_png={len(gen_pngs)}, tscn_texture2d={tex_ref_count}",
    )

    # 14. 音效消费端正向检查：有 wav 却无人播放。
    #     兼容两代消费形态：
    #       - 新结构：SFX.play / sfx_manager autoload / AudioStreamPlayer
    #       - 老结构 RUNTIME_SCRIPTS：_sfx() + load("res://assets/sfx/...")
    sfx_wavs = [
        f for f in (os.listdir(sfx_dir) if os.path.isdir(sfx_dir) else [])
        if f.endswith(".wav")
    ]
    audio_consumed = (
        "SFX.play" in new_code
        or "AudioStreamPlayer" in tscn
        or "AudioStreamPlayer" in new_code
        or "sfx_manager" in new_code
        or "SFX=" in pg
        or "_sfx(" in new_code
        or "_sfx(" in gf
        or "_sfx(" in player
        or "_sfx(" in pickup
        or 'assets/sfx' in new_code
        or 'assets/sfx' in gf
        or 'assets/sfx' in player
    )
    _check(
        "audio_consumption",
        "生成音效已接入播放（防 wav 空转）",
        (not sfx_wavs) or audio_consumed,
        f"sfx_wav={len(sfx_wavs)}, consumed={audio_consumed}",
    )

    failures = [c for c in checks if not c["ok"]]
    result = {
        "ok": not failures,
        "passed": [c["check"] for c in checks if c["ok"]],
        "failures": [{"check": f["check"], "desc": f["desc"], "detail": f["detail"]} for f in failures],
    }
    if failures:
        logger.warning("baseline_checker.failed", failures=[f["check"] for f in failures])
    else:
        logger.info("baseline_checker.passed", checks=len(checks))
    return result
