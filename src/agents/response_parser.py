"""LLM 代码响应的解析（M2-03 期二·项3 从 code_generator 抽出）。

code_generator 与 debugger 都要把 LLM 返回的文本解析成代码产物
（```gdscript 代码块 + "# 文件:" 注释 + 元数据注释），过去这套逻辑是
CodeGeneratorAgent 的私有方法，debugger 只能通过 code_generator 间接
复用——两个 Agent 之间由此产生了反向依赖。抽成模块级函数后双方平等
复用，行为与原实现逐行一致。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

#: 匹配所有代码块（仅 Godot GDScript）
_CODE_BLOCK_RE = re.compile(r'```(?:gdscript|gd)?\s*\n(.*?)\n```', re.DOTALL)

#: 代码块内的文件路径注释（GDScript 用 #，兼容 //）
_FILE_PATH_RE = re.compile(r'(?://|#)\s*文件:\s*(\S+)')

#: 元数据注释行（解析后从正文中移除）
_METADATA_LINE_RE = re.compile(r'(?://|#)\s*(任务|依赖|挂载|组件):\s*[^\n]*\n?')

#: 任务名 → 默认产物路径的关键词表（_infer_file_path 用）
_PATH_KEYWORDS: List[tuple] = [
    (("Player", "玩家"), "res://scripts/player/player_controller.gd"),
    (("GameManager", "游戏管理"), "res://scripts/game_manager.gd"),
    (("碰撞", "Collision"), "res://scripts/core/collision_handler.gd"),
    (("计分", "Score"), "res://scripts/core/score_manager.gd"),
    (("Camera", "摄像机", "相机"), "res://scripts/camera/camera_follow.gd"),
    (("Enemy", "敌人"), "res://scripts/enemy/enemy_controller.gd"),
    (("Coin", "金币", "Pickup", "拾取", "Collectible", "收集"),
     "res://scripts/collectibles/coin_controller.gd"),
    (("UI", "HUD", "界面"), "res://scripts/ui/ui_manager.gd"),
]


def parse_code_response(
    response: str, task: Dict[str, Any], engine: str
) -> List[Dict[str, Any]]:
    """解析 LLM 返回的代码响应为代码产物列表。

    Args:
        response: LLM 原始响应
        task: 任务信息（用于推断缺失的文件路径）
        engine: 游戏引擎（godot 时强制 .gd 扩展名）

    Returns:
        代码产物列表，每项含 file_path / content / language / engine / metadata
    """
    artifacts: List[Dict[str, Any]] = []

    for block in _CODE_BLOCK_RE.findall(response or ""):
        block = block.strip()
        if not block:
            continue

        # 尝试从注释中提取文件路径（GDScript 用 #，兼容 //）
        file_path_match = _FILE_PATH_RE.search(block)
        if file_path_match:
            file_path = file_path_match.group(1)
            block = _FILE_PATH_RE.sub("", block, count=1).strip()
        else:
            file_path = infer_file_path(task, engine, len(artifacts))

        # Godot：强制 .gd 扩展名（若误带其它扩展名则归一化）
        if engine == "godot" and not file_path.endswith(".gd"):
            file_path = re.sub(r'\.(cs|cpp|cc|cxx|h|csx)$', '.gd', file_path) or (file_path + ".gd")

        # 提取元数据注释后从正文中移除
        metadata = extract_metadata(block, task)
        block = _METADATA_LINE_RE.sub("", block).strip()

        artifacts.append({
            "file_path": file_path,
            "content": block,
            "language": "gdscript",
            "engine": engine,
            "metadata": metadata,
        })

    # 没有代码块时，尝试把整个响应当作代码（兼容模型直接输出源码）
    if not artifacts and (response or "").strip() and not response.strip().startswith('{'):
        if 'class_name ' in response or 'extends ' in response or 'func ' in response or 'namespace ' in response:
            artifacts.append({
                "file_path": infer_file_path(task, engine, 0),
                "content": response.strip(),
                "language": "gdscript",
                "engine": engine,
                "metadata": extract_metadata(response, task),
            })

    return artifacts


def extract_metadata(code_block: str, task: Dict[str, Any]) -> Dict[str, Any]:
    """从代码注释中提取元数据（任务/依赖/挂载/组件）。"""
    metadata: Dict[str, Any] = {
        "source_task": task.get("id", ""),
        "dependencies": [],
        "target_game_object": "",
        "required_components": [],
    }

    task_match = re.search(r'(?://|#)\s*任务:\s*(\S+)', code_block)
    if task_match:
        metadata["source_task"] = task_match.group(1)

    deps_match = re.search(r'(?://|#)\s*依赖:\s*\[([^\]]*)\]', code_block)
    if deps_match and deps_match.group(1).strip():
        metadata["dependencies"] = [d.strip() for d in deps_match.group(1).split(",")]

    mount_match = re.search(r'(?://|#)\s*挂载:\s*(\S+)', code_block)
    if mount_match:
        metadata["target_game_object"] = mount_match.group(1)

    comp_match = re.search(r'(?://|#)\s*组件:\s*(.+)', code_block)
    if comp_match:
        metadata["required_components"] = [c.strip() for c in comp_match.group(1).split(",")]

    return metadata


def infer_file_path(task: Dict[str, Any], engine: str, index: int) -> Optional[str]:
    """根据任务信息推断文件路径（LLM 未给 "# 文件:" 注释时的兜底）。

    Returns:
        res:// 路径；非 godot 引擎且无 output_files 时返回 None
        （与原 CodeGeneratorAgent._infer_file_path 行为一致）。
    """
    task_name = task.get("name", "")
    # 优先使用 output_files
    output_files = task.get("output_files", [])
    if output_files:
        return output_files[0]

    if engine == "godot":
        for keywords, path in _PATH_KEYWORDS:
            if any(kw in task_name for kw in keywords):
                return path
        if "测试" in task_name or "Test" in task_name:
            return f"res://scripts/tests/test_{index}.gd"
        safe_name = re.sub(r'[^A-Za-z0-9_]', '', task_name.replace(' ', ''))
        if safe_name:
            return f"res://scripts/{safe_name}/{safe_name}.gd"
        return f"res://scripts/generated/generated_{index}.gd"

    return None
