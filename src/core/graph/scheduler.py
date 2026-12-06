"""任务调度。

原先是 OrchestratorAgent。它不调用模型，只按依赖挑选下一条 pending 任务。
调度留在这里，不再占一个 Agent 类。
"""

from typing import Any, Dict, List, Optional

from src.core.state.game_state import TaskStatus


def _is_completed(task_plan: List[Dict[str, Any]], task_id: str) -> bool:
    for task in task_plan:
        if task.get("id") == task_id:
            return task.get("status") == TaskStatus.COMPLETED.value
    return False


def ready_tasks(state: Dict[str, Any], limit: int = 4) -> List[Dict[str, Any]]:
    """同一波可并行的任务：pending 且依赖都已完成，按计划顺序截断。

    计划顺序里的第一条就绪任务一定在结果里，避免调度指针和并行集合错开。
    """
    task_plan = state.get("task_plan") or []
    if limit < 1:
        limit = 1
    ready: List[Dict[str, Any]] = []
    for task in task_plan:
        if task.get("status") != TaskStatus.PENDING.value:
            continue
        dependencies = task.get("dependencies") or []
        if all(_is_completed(task_plan, dep_id) for dep_id in dependencies):
            ready.append(task)
            if len(ready) >= limit:
                break
    return ready


def select_next_task(state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """返回下一条依赖已满足的 pending 任务，没有则返回 None。"""
    wave = ready_tasks(state, limit=1)
    if not wave:
        return None
    task = wave[0]
    return {
        "task_id": task.get("id"),
        "task_type": task.get("type"),
        "assigned_agent": task.get("assigned_agent"),
    }


def assign_or_finish(state: Dict[str, Any]) -> Dict[str, Any]:
    """给图节点用：有任务则写入 current_task_id，否则结束工作流。"""
    next_task = select_next_task(state)
    if not next_task:
        return {
            "current_phase": "workflow_complete",
            "is_complete": True,
        }
    return {
        "current_task_id": next_task.get("task_id"),
        "current_phase": "task_assigned",
    }


def workflow_progress(state: Dict[str, Any]) -> Dict[str, Any]:
    """按任务状态统计进度。failed 既不算完成，也不算 pending。"""
    task_plan = state.get("task_plan", [])
    total_tasks = len(task_plan)
    if total_tasks == 0:
        return {
            "total": 0,
            "completed": 0,
            "in_progress": 0,
            "pending": 0,
            "progress": 0.0,
        }

    completed = sum(1 for t in task_plan if t.get("status") == TaskStatus.COMPLETED.value)
    in_progress = sum(1 for t in task_plan if t.get("status") == TaskStatus.IN_PROGRESS.value)
    pending = sum(1 for t in task_plan if t.get("status") == TaskStatus.PENDING.value)
    return {
        "total": total_tasks,
        "completed": completed,
        "in_progress": in_progress,
        "pending": pending,
        "progress": completed / total_tasks,
    }
