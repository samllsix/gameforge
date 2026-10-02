"""GDScript 源码风格归一化——行首 tab 统一拉平为 4 空格。

背景（2026-09-28 实测，gf_mul51lxy2zq）：GDScript 禁止同一文件混用
tab/space 缩进，一旦混用直接 Parse Error（"Used tab character for
indentation instead of space as used before"），整个文件加载失败、
场景挂载链全断。LLM 生成的代码经常一部分函数 4 空格、另一部分 tab
（参照模板生成但缩进自顾自跑飞），文本基线检查发现不了，只有真实
Godot 冒烟能抓——而冒烟在发布门禁末端，用户已经点了导出才炸。

安全性：
- 只转换**行首** tab（缩进），行内内容与字符串字面量一概不动
- 全 tab 文件 → 全 space（仍合法，且与项目约定一致）
- 全 space 文件 → 原样返回（changed=False，调用方可免写盘）
- GDScript 字符串不可跨行，行首不可能落在多行字符串内部，转换无副作用
"""

import re
from typing import Tuple

#: 项目约定缩进宽度（godot_templates / scene_builder 均为 4 空格）
SPACES_PER_TAB = 4

_LEADING_WS = re.compile(r"^[ \t]+")


def normalize_indentation(
    content: str, spaces_per_tab: int = SPACES_PER_TAB
) -> Tuple[str, bool]:
    """把行首 tab 统一转空格。返回 (新内容, 是否有改动)。"""
    if "\t" not in content:
        return content, False
    out = []
    changed = False
    for line in content.split("\n"):
        m = _LEADING_WS.match(line)
        if m and "\t" in m.group(0):
            ws = m.group(0).replace("\t", " " * spaces_per_tab)
            line = ws + line[m.end():]
            changed = True
        out.append(line)
    return "\n".join(out), changed


def has_mixed_indentation(content: str) -> bool:
    """文件是否混用 tab/space 行首缩进（GDScript 必挂的形态）。

    同一行内 ` \\t` 混排也算—— Godot 对缩进字符不一致零容忍。
    """
    saw_tab = saw_space = False
    for line in content.split("\n"):
        m = _LEADING_WS.match(line)
        if not m:
            continue
        ws = m.group(0)
        if "\t" in ws:
            saw_tab = True
        if " " in ws:
            saw_space = True
        if saw_tab and saw_space:
            return True
    return False
