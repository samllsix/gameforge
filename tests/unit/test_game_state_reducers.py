"""M1-06：GameDevState.task_plan reducer（merge_task_plan）回归测试。

背景：task_plan 修复前无 Annotated reducer（LastValue 语义），任务状态靠
**整体替换**传递——planner / code_generator / _run_specialist_task 都回传
完整清单，漏返回或基于过期快照回传时，后写覆盖先写，已完成任务被回滚成
pending，编排器无限重派（E2E 实测踩坑）。

本测试锁定按 id 合并 + completed 终态保护的契约。
"""
from typing import Any, Dict, List, get_args

from src.core.state.game_state import (
    GameDevState,
    TaskStatus,
    merge_task_plan,
)


def _task(tid: str, status: str = "pending", **extra) -> dict:
    return {"id": tid, "name": tid, "type": "code", "status": status, **extra}


# ── 基础合并语义 ──────────────────────────────────────────────


def test_none_old_returns_copy_of_new():
    new = [_task("t1")]
    out = merge_task_plan(None, new)
    assert out == new
    assert out is not new and out[0] is not new[0]  # 副本，避免调用方被改动


def test_empty_new_returns_copy_of_old():
    old = [_task("t1")]
    out = merge_task_plan(old, [])
    assert out == old
    assert out is not old and out[0] is not old[0]


def test_same_id_status_advances():
    old = [_task("t1", "pending")]
    new = [_task("t1", "completed")]
    out = merge_task_plan(old, new)
    assert out == [_task("t1", "completed")]


def test_new_ids_appended_order_preserved():
    old = [_task("t1"), _task("t2")]
    new = [_task("t3"), _task("t1", "completed")]
    out = merge_task_plan(old, new)
    assert [t["id"] for t in out] == ["t1", "t2", "t3"]
    assert out[0]["status"] == "completed"
    assert out[2] == _task("t3")


def test_id_less_tasks_appended_not_merged():
    old = [{"name": "no-id", "status": "pending"}]
    new = [{"name": "no-id", "status": "completed"}]
    out = merge_task_plan(old, new)
    assert len(out) == 2  # 无 id 无法对齐，按新任务追加


def test_inputs_not_mutated():
    old = [_task("t1", "pending")]
    new = [_task("t1", "completed")]
    merge_task_plan(old, new)
    assert old[0]["status"] == "pending"
    assert new[0]["status"] == "completed"


# ── 终态保护（M1-06 核心回归） ────────────────────────────────


def test_completed_not_rolled_back_by_stale_snapshot():
    """过期快照把 completed 回滚成 pending → 无限重派的直接复现。"""
    old = [_task("t1", "completed"), _task("t2", "pending")]
    new = [_task("t1", "pending")]  # 基于 t1 完成前的快照回传
    out = merge_task_plan(old, new)
    assert out[0]["status"] == "completed"
    assert out[1]["status"] == "pending"


def test_completed_can_be_reaffirmed():
    old = [_task("t1", "completed")]
    new = [_task("t1", "completed")]
    out = merge_task_plan(old, new)
    assert out == [_task("t1", "completed")]


def test_failed_not_protected_allows_retry():
    """failed 不设防：fix 流水线可把任务重新派发。"""
    old = [_task("t1", "failed")]
    new = [_task("t1", "in_progress")]
    out = merge_task_plan(old, new)
    assert out[0]["status"] == "in_progress"


# ── 生产路径形态：完整清单回传 ────────────────────────────────


def test_full_list_return_merges_only_changed_task():
    """code_generator._mark_task_completed 的形态：回传完整清单，
    只有当前任务状态变化，其余任务（含其他节点的标记）不被冲掉。"""
    old = [
        _task("t1", "completed"),
        _task("t2", "pending"),
        _task("t3", "pending"),
    ]
    new = [dict(t) for t in old]
    new[1]["status"] = "completed"  # t2 完成
    out = merge_task_plan(old, new)
    assert [t["status"] for t in out] == ["completed", "completed", "pending"]


def test_partial_return_does_not_drop_other_tasks():
    """漏返回其余任务时（只回当前任务），不再整体替换丢状态。"""
    old = [_task("t1", "completed"), _task("t2", "pending")]
    out = merge_task_plan(old, [_task("t2", "completed")])
    assert [t["status"] for t in out] == ["completed", "completed"]


# ── TypedDict 接线锁定 ───────────────────────────────────────


def test_task_plan_annotated_with_merge_task_plan():
    """防止将来有人把 Annotated 摘掉，退回 LastValue 语义。"""
    args = get_args(GameDevState.__annotations__["task_plan"])
    assert List[Dict[str, Any]] == args[0]  # 底层类型仍是任务清单
    assert merge_task_plan in args  # reducer 已挂上


def test_completed_status_value_matches_enum():
    assert TaskStatus.COMPLETED.value == "completed"
