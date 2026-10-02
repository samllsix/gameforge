"""GameForge - gd-guard 安全闸门 Python 接线

gd-guard 是 Rust 编写的静态安全扫描器(tools/gd-guard/),
对 LLM 生成的 .gd 脚本、.tscn 场景、project.godot 做危险 API 黑名单
扫描与结构校验(执行/文件/网络/联机类 API 一票否决)。

本模块负责: 定位二进制、调用扫描、解析 JSON 判定。
二进制缺失时返回 available=False, 调用方按"跳过该层、不拦"处理(优雅降级)。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog

logger = structlog.get_logger()

# 危险 API 黑名单。**单一事实源是 Rust 侧 tools/gd-guard/src/main.rs 的
# BLOCK_PATTERNS**（真正执行拦截的那一份）；此处是它的 Python 镜像，仅供代码
# 生成提示词使用——生成时就告诉 LLM 别用，比生成后拦截便宜一个数量级。
# 两侧必须逐项一致，由 tests/unit/test_gd_guard_blacklist_sync.py 断言（改一侧
# 必须同步另一侧，否则测试红）。
# 顺序刻意与 BLOCK_PATTERNS 保持一致，方便肉眼 diff。
DANGEROUS_APIS = [
    # 执行
    "OS.execute", "OS.create_process", "OS.shell_open",
    # 文件
    "FileAccess", "DirAccess", "FileAccess.open_encrypted", "ResourceSaver.save",
    # 网络
    "TCPServer", "StreamPeerTCP", "UDPServer", "PacketPeerUDP", "PacketPeerStream",
    "HTTPRequest", "HTTPClient", "WebSocketPeer", "WebSocketMultiplayerPeer",
    # 联机
    "ENetMultiplayerPeer", "MultiplayerAPI", "SceneMultiplayer",
    # Web 逃逸 / 运行时反射 / 引擎探针
    "JavaScriptBridge",
    "ClassDB.class_call_static", "ClassDB.instantiate",
    "Performance.get_monitor", "Engine.get_frames()",
]
_repo_root = Path(__file__).resolve().parents[3]


def _guard_binary_names() -> List[str]:
    """按平台返回 gd-guard 二进制的候选文件名。

    Cargo 只在 Windows 上给可执行文件加 ``.exe``，Linux/macOS 的产物是不带
    后缀的 ``gd-guard``（Cargo.toml 未声明 [[bin]]，二进制名取 package name）。
    此前这里只找 ``gd-guard.exe``，导致类 Unix 平台即使 ``cargo build`` 成功
    也定位不到，``scan_project`` 永远返回 unavailable——安全闸门静默失效。
    两个名字都找，顺序按平台优先。
    """
    if sys.platform == "win32":
        return ["gd-guard.exe", "gd-guard"]
    return ["gd-guard", "gd-guard.exe"]


#: CI 预编译二进制的平台目录名（tools/gd-guard/bin/<平台>/gd-guard[.exe]）。
#: 免去每人本地 cargo build；优先于本地 target/ 构建产物。
_GUARD_BIN_PLATFORM_DIR = {
    "win32": "windows",
    "darwin": "macos",
    "linux": "linux",
}.get(sys.platform, "linux")


def find_guard() -> Optional[str]:
    """定位 gd-guard 二进制: CI 预编译 bin/ → 仓库构建产物 → PATH。

    找不到返回 None。M5-02：调用方（/health、workflow）必须把"找不到"
    当作显式状态暴露，而不是静默失败开放。
    """
    # 1) CI 预编译的三平台二进制
    for name in _guard_binary_names():
        candidate = (
            _repo_root / "tools" / "gd-guard" / "bin" / _GUARD_BIN_PLATFORM_DIR / name
        )
        if candidate.is_file():
            return str(candidate)

    # 2) 本地 cargo build 产物
    for name in _guard_binary_names():
        for candidate in (
            _repo_root / "tools" / "gd-guard" / "target" / "release" / name,
            _repo_root / "tools" / "gd-guard" / "target" / "debug" / name,
        ):
            if candidate.is_file():
                return str(candidate)

    # 3) PATH
    from shutil import which

    for name in _guard_binary_names():
        found = which(name)
        if found:
            return found
    return None


def scan_project(project_path: str, timeout: float = 120.0) -> Dict[str, Any]:
    """扫描整个生成项目。

    返回:
        {
          "available": bool,      # 闸门是否可用(二进制存在)
          "verdict": "allow"|"block"|"unavailable",
          "findings": [...],      # 每项 {file,line,rule,detail,snippet}
          "scanned": {...},
        }
    闸门自身崩溃/超时按 available=False 处理(失败开放, 由其它门禁兜底)。
    """
    guard = find_guard()
    if not guard:
        return {"available": False, "verdict": "unavailable", "findings": [], "scanned": {}}
    try:
        proc = subprocess.run(
            [guard, "scan", str(project_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        body = json.loads(proc.stdout or "{}")
        verdict = "block" if proc.returncode == 1 else "allow"
        if proc.returncode not in (0, 1):
            # 用法/IO 错误: 不当判定, 视为不可用
            logger.warning("gd_guard.error_exit", code=proc.returncode, stderr=(proc.stderr or "")[-200:])
            return {"available": False, "verdict": "unavailable", "findings": [], "scanned": {}}
        result = {
            "available": True,
            "verdict": verdict,
            "findings": body.get("findings", []),
            "scanned": body.get("scanned", {}),
        }
        if verdict == "block":
            logger.warning("gd_guard.blocked", findings=result["findings"][:3])
        else:
            logger.info("gd_guard.allow", scanned=result["scanned"])
        return result
    except subprocess.TimeoutExpired:
        logger.warning("gd_guard.timeout", timeout=timeout)
        return {"available": False, "verdict": "unavailable", "findings": [], "scanned": {}}
    except Exception as e:  # noqa: BLE001
        logger.warning("gd_guard.failed", error=str(e))
        return {"available": False, "verdict": "unavailable", "findings": [], "scanned": {}}
