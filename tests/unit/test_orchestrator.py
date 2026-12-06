"""调度函数测试。编排不再是 Agent，行为与原 OrchestratorAgent 一致。"""

import asyncio

from src.core.graph.scheduler import assign_or_finish, ready_tasks, select_next_task, workflow_progress
from src.core.state.game_state import TaskStatus


class TestScheduler:
    def test_workflow_progress_empty(self):
        progress = workflow_progress({"task_plan": []})
        assert progress["total"] == 0
        assert progress["progress"] == 0.0

    def test_workflow_progress_all_pending(self, sample_game_state):
        progress = workflow_progress(sample_game_state)
        assert progress["total"] == 3
        assert progress["completed"] == 0
        assert progress["pending"] == 3
        assert progress["progress"] == 0.0

    def test_workflow_progress_partial(self, sample_game_state):
        state = sample_game_state.copy()
        state["task_plan"] = [
            {**state["task_plan"][0], "status": TaskStatus.COMPLETED.value},
            {**state["task_plan"][1], "status": TaskStatus.IN_PROGRESS.value},
            state["task_plan"][2],
        ]
        progress = workflow_progress(state)
        assert progress["completed"] == 1
        assert progress["in_progress"] == 1
        assert progress["pending"] == 1
        assert progress["progress"] == 1 / 3

    def test_workflow_progress_all_complete(self, completed_state):
        progress = workflow_progress(completed_state)
        assert progress["completed"] == 3
        assert progress["pending"] == 0
        assert progress["progress"] == 1.0

    def test_ready_wave_includes_independent_tasks_up_to_limit(self):
        state = {
            "task_plan": [
                {"id": "a", "status": "pending", "dependencies": [], "type": "code"},
                {"id": "b", "status": "pending", "dependencies": [], "type": "scene"},
                {"id": "c", "status": "pending", "dependencies": ["a"], "type": "code"},
                {"id": "d", "status": "pending", "dependencies": [], "type": "audio"},
            ]
        }
        wave = ready_tasks(state, limit=2)
        assert [task["id"] for task in wave] == ["a", "b"]

    def test_ready_wave_skips_unfinished_dependency(self, sample_game_state):
        state = sample_game_state.copy()
        state["task_plan"] = [
            {**state["task_plan"][0], "status": TaskStatus.PENDING.value},
            {**state["task_plan"][1], "status": TaskStatus.PENDING.value},
        ]
        wave = ready_tasks(state, limit=4)
        assert [task["id"] for task in wave] == ["task-001"]

    def test_get_next_task_first(self, sample_game_state):
        next_task = select_next_task(sample_game_state)
        assert next_task is not None
        assert next_task["task_id"] == "task-001"

    def test_get_next_task_blocked_by_dependency(self, sample_game_state):
        state = sample_game_state.copy()
        state["task_plan"] = [
            {**state["task_plan"][0], "status": TaskStatus.PENDING.value},
            {**state["task_plan"][1], "status": TaskStatus.PENDING.value},
        ]
        next_task = select_next_task(state)
        assert next_task["task_id"] == "task-001"

    def test_get_next_task_after_first_complete(self, sample_game_state):
        state = sample_game_state.copy()
        state["task_plan"] = [
            {**state["task_plan"][0], "status": TaskStatus.COMPLETED.value},
            {**state["task_plan"][1], "status": TaskStatus.PENDING.value},
        ]
        next_task = select_next_task(state)
        assert next_task is not None
        assert next_task["task_id"] == "task-002"

    def test_get_next_task_all_done(self, completed_state):
        assert select_next_task(completed_state) is None

    def test_get_next_task_empty_plan(self):
        assert select_next_task({"task_plan": []}) is None

    def test_get_next_task_skips_in_progress(self, sample_game_state):
        state = sample_game_state.copy()
        state["task_plan"] = [
            {**state["task_plan"][0], "status": TaskStatus.IN_PROGRESS.value},
            {**state["task_plan"][1], "status": TaskStatus.PENDING.value},
        ]
        assert select_next_task(state) is None

    def test_assign_with_tasks(self, sample_game_state):
        result = assign_or_finish(sample_game_state)
        assert result["current_task_id"] == "task-001"
        assert result["current_phase"] == "task_assigned"

    def test_assign_no_tasks(self):
        result = assign_or_finish({"task_plan": []})
        assert result["is_complete"] is True
        assert result["current_phase"] == "workflow_complete"


class TestOrchestratorWiring:
    """图节点调用 scheduler，workflow 不再持有第二份派活实现。"""

    def test_orchestrator_node_assigns_task(self, sample_config, sample_game_state):
        from src.core.graph.workflow import GameDevWorkflow

        wf = GameDevWorkflow.__new__(GameDevWorkflow)
        wf.config = sample_config

        result = asyncio.run(wf._orchestrator_node(sample_game_state))

        assert result["current_task_id"] == "task-001"
        assert result["current_phase"] == "task_assigned"

    def test_orchestrator_node_completes_when_nothing_ready(self, sample_config, completed_state):
        from src.core.graph.workflow import GameDevWorkflow

        wf = GameDevWorkflow.__new__(GameDevWorkflow)
        wf.config = sample_config

        result = asyncio.run(wf._orchestrator_node(completed_state))

        assert result["is_complete"] is True
        assert result["current_phase"] == "workflow_complete"

    def test_workflow_has_no_duplicate_dispatch_implementation(self):
        from src.core.graph.workflow import GameDevWorkflow

        assert not hasattr(GameDevWorkflow, "_get_all_ready_tasks")
        assert not hasattr(GameDevWorkflow, "_is_task_completed")
        assert not hasattr(GameDevWorkflow, "orchestrator")
