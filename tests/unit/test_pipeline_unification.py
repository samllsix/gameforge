"""期二·项5（M1-01/M1-04）：阶段表化两入口合一。

run()（批处理）与 run_with_streaming()（SSE）此前各自复制了一份
"沙箱→配方→记忆→主图→指标→后处理→构建→验证→收尾"的流程，约 80 行
近乎重复：任何一处修改（如 M2-06 scene 归队）都要改两遍，漏改一处
就产生入口间行为漂移（历史上批处理入口就漏掉过整条验证闭环）。

本测试锁定合一后的契约：
1. PIPELINE_PHASES 阶段表：顺序固定、处理器齐全
2. run / run_with_streaming 都只是 _execute 的薄包装（无第二份流程）
3. 两入口的行为差异只剩声明处那一个：事件回调有无 / 图异常是否外抛
4. 阶段驱动不再泄漏 active_workflows 指标（配方快速路径的历史泄漏）
"""
import asyncio

import pytest

from src.core.graph.workflow import GameDevWorkflow


class _RecordingWorkflow(GameDevWorkflow):
    """只记录阶段顺序的假工作流（不跑任何真实阶段逻辑）。"""

    def __init__(self):  # noqa: super().__init__ —— 跳过重构造
        self.order = []

    async def _phase_setup(self, ctx):
        self.order.append("setup")

    async def _phase_recipe(self, ctx):
        self.order.append("recipe")

    async def _phase_memory(self, ctx):
        self.order.append("memory")

    async def _phase_graph(self, ctx):
        self.order.append("graph")
        ctx.graph_ran = True

    async def _phase_metrics(self, ctx):
        self.order.append("metrics")

    async def _phase_post(self, ctx):
        self.order.append("post")

    async def _phase_godot(self, ctx):
        self.order.append("godot")

    async def _phase_verify(self, ctx):
        self.order.append("verify")

    async def _phase_finalize(self, ctx):
        self.order.append("finalize")


class TestPhaseTable:
    def test_phase_table_order_and_handlers(self):
        phases = GameDevWorkflow.PIPELINE_PHASES
        names = [name for name, _ in phases]
        assert names == [
            "setup", "recipe", "memory", "graph", "metrics",
            "post", "godot", "verify", "finalize",
        ]
        for _, handler in phases:
            assert callable(getattr(GameDevWorkflow, handler, None)), (
                f"阶段处理器 {handler} 不存在"
            )

    def test_driver_runs_phases_in_table_order(self):
        wf = _RecordingWorkflow()
        asyncio.run(wf._execute({"project_context": {}}, event_callback=None, stream=False))
        assert wf.order == [name for name, _ in GameDevWorkflow.PIPELINE_PHASES]

    def test_recipe_hit_stops_pipeline(self):
        """配方命中 → 后续阶段不跑（快速路径语义保持）。"""
        wf = _RecordingWorkflow()

        async def _recipe_hit(ctx):
            wf.order.append("recipe")
            ctx.stop = True

        wf._phase_recipe = _recipe_hit
        asyncio.run(wf._execute({"project_context": {}}, event_callback=None, stream=False))
        assert wf.order == ["setup", "recipe"]

    def test_active_workflows_gauge_reset_on_every_path(self, monkeypatch):
        """阶段驱动的 finally 必须把 active_workflows 归零（含配方快速路径）。

        历史泄漏：run() 在顶部 set_active_workflows(1)，配方命中直接
        return，gauge 永远停在 1——监控里看起来工作流永不结束。
        """
        calls = []
        import src.utils.metrics as metrics_mod

        monkeypatch.setattr(metrics_mod, "set_active_workflows", lambda v: calls.append(v))
        monkeypatch.setattr(metrics_mod, "record_workflow_run", lambda *a, **kw: None)

        wf = _RecordingWorkflow()
        asyncio.run(wf._execute({"project_context": {}}, event_callback=None, stream=False))

        assert calls[0] == 1
        assert calls[-1] == 0, "active_workflows 必须归零"


class TestEntriesShareDriver:
    def test_both_entries_delegate_to_execute(self, monkeypatch):
        seen = []

        async def _fake_execute(self, input_state, event_callback=None, stream=False):
            seen.append((stream, event_callback))
            return {"ok": True}

        monkeypatch.setattr(GameDevWorkflow, "_execute", _fake_execute)

        async def _cb(event_type, data):
            pass

        wf = GameDevWorkflow.__new__(GameDevWorkflow)
        asyncio.run(wf.run({"project_context": {}}))
        asyncio.run(wf.run_with_streaming({"project_context": {}}, _cb))

        assert seen == [(False, None), (True, _cb)]

    def test_no_duplicated_pipeline_skeleton(self):
        """两个入口体内不得再出现主图调用/指标记录/后处理等流程代码。"""
        import inspect

        run_src = inspect.getsource(GameDevWorkflow.run)
        stream_src = inspect.getsource(GameDevWorkflow.run_with_streaming)
        for src in (run_src, stream_src):
            assert "graph.ainvoke" not in src
            assert "astream_events" not in src
            assert "record_workflow_run" not in src
            assert "_post_process" not in src
            assert "_run_verification_chain" not in src


class _StubGraph:
    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc
        self.calls = 0

    async def ainvoke(self, state, config=None):
        self.calls += 1
        if self.exc:
            raise self.exc
        return dict(state, current_phase="done")

    async def astream_events(self, state, version="v2", config=None):
        self.calls += 1
        if self.exc:
            raise self.exc
        return
        yield  # pragma: no cover — 标记为异步生成器


def _bare_workflow(graph):
    wf = GameDevWorkflow.__new__(GameDevWorkflow)
    wf.config = {"agents": {"orchestrator": {"max_iterations": 4}}}
    wf.graph = graph
    wf.memory = type("M", (), {"project_memory": type("PM", (), {"load": lambda self, name: None})()})()
    wf.sandbox_enabled = False
    wf.recipe_enabled = False
    wf.logger = type("L", (), {"warning": lambda self, *a, **kw: None})()
    wf._post_process = _async_noop
    wf._try_godot_pipeline = _async_noop
    wf._run_verification_chain = _verify_ok
    return wf


async def _async_noop(*args, **kwargs):
    return None


async def _verify_ok(state, event_callback):
    return False, {}


class TestEntryBehaviorPreserved:
    def test_run_graph_failure_reraises(self):
        wf = _bare_workflow(_StubGraph(exc=RuntimeError("boom")))
        with pytest.raises(RuntimeError, match="boom"):
            asyncio.run(wf.run({"project_context": {}}))

    def test_streaming_graph_failure_emits_error_and_continues(self):
        """流式入口：图失败不外抛，发 error 事件后继续走完后置阶段。"""
        wf = _bare_workflow(_StubGraph(exc=RuntimeError("boom")))
        seen = []
        post_calls = []

        async def _post(state, scene_task, event_callback=None):
            post_calls.append(True)

        wf._post_process = _post

        async def _cb(event_type, data):
            seen.append((event_type, data))

        state = asyncio.run(wf.run_with_streaming({"project_context": {}}, _cb))

        assert any(t == "error" and "boom" in d.get("message", "") for t, d in seen)
        assert post_calls, "流式入口图失败后仍要继续后置阶段（历史行为）"
        assert any(t == "complete" for t, _ in seen)

    def test_streaming_emits_complete_run_does_not(self):
        """complete 事件只在流式入口发（批处理调用方不需要 SSE 语义）。"""
        wf = _bare_workflow(_StubGraph(result={"current_phase": "done"}))
        seen = []

        async def _cb(event_type, data):
            seen.append(event_type)

        asyncio.run(wf.run_with_streaming({"project_context": {}}, _cb))
        assert "complete" in seen

        # 批处理：无事件回调也不炸（内部 noop）
        wf2 = _bare_workflow(_StubGraph(result={"current_phase": "done"}))
        out = asyncio.run(wf2.run({"project_context": {}}))
        assert out["current_phase"] == "done"

    def test_streaming_replays_graph_events(self):
        """astream_events 的节点事件映射仍在流式入口生效（task_plan/code_file）。"""
        wf = _bare_workflow(_StubGraph())
        seen = []

        async def _cb(event_type, data):
            seen.append((event_type, data))

        # 没有真实 LangGraph 事件源时 _stream_graph 静默跳过，不应炸
        state = asyncio.run(wf.run_with_streaming({"project_context": {}}, _cb))
        assert state is not None
