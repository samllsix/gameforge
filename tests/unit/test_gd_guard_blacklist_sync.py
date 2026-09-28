"""C4：gd-guard 黑名单两侧一致性（单一事实源 = Rust BLOCK_PATTERNS）。

背景：危险 API 黑名单存在两份副本——
  - Rust `tools/gd-guard/src/main.rs` 的 `BLOCK_PATTERNS`：**真正执行拦截**的那份；
  - Python `src/engine/godot/gd_guard.py` 的 `DANGEROUS_APIS`：仅供代码生成
    提示词使用（生成时就禁用，比生成后拦截便宜一个数量级）。
历史上两份漂移过：Python 侧缺了 `FileAccess.open_encrypted`、
`ClassDB.class_call_static`、`ClassDB.instantiate`、`Performance.get_monitor`、
`Engine.get_frames()` 五项，导致提示词里没禁、模型照写不误。

本测试直接解析 Rust 源码，断言两侧**逐项一致**（集合相等 + 无重复 + 顺序一致），
使任何单侧修改都会立刻变红，迫使改的人同步另一侧。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.engine.godot.gd_guard import DANGEROUS_APIS

_MAIN_RS = (
    Path(__file__).resolve().parents[2] / "tools" / "gd-guard" / "src" / "main.rs"
)

# 每项是一个 ("pattern", "描述") 元组；只取第一个字符串字面量。
_TUPLE_FIRST = re.compile(r'\(\s*"([^"]+)"\s*,')


def _rust_block_patterns() -> list[str]:
    """从 main.rs 里抠出 BLOCK_PATTERNS 的 pattern 列表。"""
    src = _MAIN_RS.read_text(encoding="utf-8")
    start = src.index("const BLOCK_PATTERNS")
    body = src[start:]
    end = body.index("];")
    body = body[:end]
    patterns = _TUPLE_FIRST.findall(body)
    # 防止"解析悄悄失败 → 拿到空列表 → 断言意外通过"
    assert len(patterns) >= 20, f"BLOCK_PATTERNS 解析异常，只拿到 {len(patterns)} 项"
    return patterns


def test_rust_main_rs_exists():
    assert _MAIN_RS.is_file(), f"找不到 gd-guard 源码: {_MAIN_RS}"


def test_python_blacklist_matches_rust_exactly():
    """两侧集合必须完全相等 —— 少一项是多放行，多一项是误报。"""
    rust = _rust_block_patterns()
    py = list(DANGEROUS_APIS)

    missing = [p for p in rust if p not in py]  # Rust 拦、Python 提示词没禁
    extra = [p for p in py if p not in rust]    # Python 禁、Rust 其实不拦
    assert not missing, (
        f"DANGEROUS_APIS 缺少 Rust 已拦截的 {len(missing)} 项: {missing}\n"
        "→ 这些 API 不会被写进生成提示词，模型仍可能生成"
    )
    assert not extra, (
        f"DANGEROUS_APIS 多出 Rust 未定义的 {len(extra)} 项: {extra}\n"
        "→ 提示词会禁止一个闸门实际不拦的 API，造成口径不一致"
    )


def test_ordering_matches_rust():
    """顺序也按 Rust 走，方便肉眼 diff 两份文件。"""
    assert list(DANGEROUS_APIS) == _rust_block_patterns()


def test_no_duplicates():
    dupes = {p for p in DANGEROUS_APIS if DANGEROUS_APIS.count(p) > 1}
    assert not dupes, f"DANGEROUS_APIS 存在重复项: {sorted(dupes)}"


def test_key_apis_present():
    """回归锁：曾被漏掉的 5 项反射/探针类 API 必须在册。"""
    for api in (
        "FileAccess.open_encrypted",
        "ClassDB.class_call_static",
        "ClassDB.instantiate",
        "Performance.get_monitor",
        "Engine.get_frames()",
    ):
        assert api in DANGEROUS_APIS, f"{api} 回归缺失"


@pytest.mark.parametrize("api", ["OS.execute", "JavaScriptBridge", "HTTPRequest"])
def test_core_apis_present(api: str):
    assert api in DANGEROUS_APIS
