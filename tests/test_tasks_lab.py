import time
import asyncio
import time

from browser_use_mcp.tasks_lab import TERMINAL_STATES, TaskManager, TaskRecord


# ---------- Issue 9: 默认值与常量 ----------


def test_default_values():
    """新建一个 TaskRecord，检查默认值都对。"""
    record = TaskRecord(task_id="a", prompt="hi")

    assert record.task_id == "a"
    assert record.prompt == "hi"
    assert record.status == "queued"

    # created_at 是 float
    assert isinstance(record.created_at, float)

    # 其余默认值都是 None
    assert record.started_at is None
    assert record.finished_at is None
    assert record.result is None
    assert record.error is None
    assert record.handle is None


def test_created_at_is_fresh_per_instance():
    """连续创建两个记录，created_at 应该是各自当前时间（不相同）。"""
    first = TaskRecord(task_id="a", prompt="hi")
    time.sleep(0.01)  # 让时间往前走一点点，避免浮点巧合相等
    second = TaskRecord(task_id="b", prompt="hi")

    assert second.created_at > first.created_at

    # 顺便校验是合理的时间戳（不是 0，也不是未来）
    now = time.time()
    assert first.created_at <= now
    assert now - first.created_at < 5  # 5 秒内，说明是刚创建的


def test_terminal_states():
    """TERMINAL_STATES 判断是否结束。"""
    assert "completed" in TERMINAL_STATES
    assert "failed" in TERMINAL_STATES
    assert "cancelled" in TERMINAL_STATES

    # 还没结束的状态不能在里面
    assert "queued" not in TERMINAL_STATES
    assert "running" not in TERMINAL_STATES


# ---------- Issue 10: snapshot() 与 _iso() ----------


def test_snapshot_fresh_record():
    """刚创建的记录：只有 4 个必有的 key，其他都不出现。"""
    record = TaskRecord(task_id="a", prompt="hi")
    snap = record.snapshot()

    assert snap["task_id"] == "a"
    assert snap["status"] == "queued"
    assert snap["prompt"] == "hi"
    assert isinstance(snap["created_at"], str)  # 是字符串，不是 float

    assert "started_at" not in snap
    assert "finished_at" not in snap
    assert "duration_seconds" not in snap
    assert "result" not in snap
    assert "error" not in snap


def test_snapshot_with_times():
    """started_at 和 finished_at 都有时，输出 duration_seconds。"""
    record = TaskRecord(task_id="a", prompt="hi")
    record.started_at = 1_000.0
    record.finished_at = 1_002.5

    snap = record.snapshot()

    assert "started_at" in snap
    assert "finished_at" in snap
    assert snap["duration_seconds"] == 2.5

    # 再试一个需要四舍五入的
    record.finished_at = 1_000.0 + 1.234567
    snap = record.snapshot()
    assert snap["duration_seconds"] == 1.23


def test_snapshot_with_empty_result():
    """空字典也是合法结果，不能被漏掉。"""
    record = TaskRecord(task_id="a", prompt="hi")
    record.result = {}

    snap = record.snapshot()
    assert "result" in snap
    assert snap["result"] == {}


def test_snapshot_with_error():
    """error 非空时才出现。"""
    record = TaskRecord(task_id="a", prompt="hi")
    record.error = "boom"

    snap = record.snapshot()
    assert snap["error"] == "boom"


def test_snapshot_only_started_no_duration():
    """只有 started_at 没有 finished_at：输出 started_at，但不输出 duration_seconds。"""
    record = TaskRecord(task_id="a", prompt="hi")
    record.started_at = 1_000.0

    snap = record.snapshot()
    assert "started_at" in snap
    assert "duration_seconds" not in snap

# ---------- Issue 11: TaskManager 容器 ----------

def test_manager_submit_creates_record():
    """submit 返回一条 queued 记录，task_id 是 12 位十六进制。"""
    manager = TaskManager()
    record = manager.submit("hello", lambda: None)

    assert record.status == "queued"
    assert len(record.task_id) == 12
    # 12 位十六进制 = 只由 0-9a-f 组成
    assert all(c in "0123456789abcdef" for c in record.task_id)
    # 已经存进容器
    assert manager.get(record.task_id) is record


def test_manager_submit_unique_ids():
    """连续提交两次，task_id 不能撞（uuid4 的随机性）。"""
    manager = TaskManager()
    a = manager.submit("hello", lambda: None)
    b = manager.submit("world", lambda: None)

    assert a.task_id != b.task_id


def test_manager_get_unknown_returns_none():
    """get 不存在的 id 返回 None，而不是抛 KeyError。"""
    manager = TaskManager()
    assert manager.get("nope") is None


def test_manager_list_sorted_desc():
    """list() 按 created_at 倒序：300, 200, 100。"""
    manager = TaskManager()
    a = manager.submit("a", lambda: None)
    a.created_at = 100.0
    b = manager.submit("b", lambda: None)
    b.created_at = 300.0
    c = manager.submit("c", lambda: None)
    c.created_at = 200.0

    result = manager.list()

    assert [r.task_id for r in result] == [b.task_id, c.task_id, a.task_id]


def test_manager_list_limit():
    """limit 截断；limit=0 或负数也至少返回 1 条，不报错。"""
    manager = TaskManager()
    for i in range(3):
        r = manager.submit(f"p{i}", lambda: None)
        r.created_at = float(100 + i)

    assert len(manager.list(limit=2)) == 2
    assert len(manager.list(limit=0)) == 1
    assert len(manager.list(limit=-5)) == 1

# ---------- Issue 12: submit v2 与 _run 正常路径 ----------


def test_manager_submit_runs_in_background():
    """submit 之后任务在后台跑，状态经过 queued → running → completed。"""

    async def fake_runner():
        await asyncio.sleep(0.02)
        return {"ok": True}

    async def scenario():
        manager = TaskManager()
        record = manager.submit("hello", fake_runner)

        # 1) 刚 submit：create_task 只是排队，协程还没跑起来
        assert record.status == "queued"
        assert record.handle is not None
        assert record.started_at is None
        assert record.finished_at is None

        # 2) yield 一次，让事件循环有机会启动 _run 协程
        #    它会跑到 `await runner()` 处停住，所以状态已经切到 running
        await asyncio.sleep(0)
        assert record.status == "running"
        assert record.started_at is not None
        assert record.finished_at is None  # 还在跑

        # 3) 等任务彻底结束
        await record.handle
        assert record.status == "completed"
        assert record.result == {"ok": True}
        assert record.finished_at is not None
        assert record.finished_at >= record.started_at

    asyncio.run(scenario())

# ---------- Issue 13: _run 失败路径与部分结果 ----------


class _PartialError(Exception):
    """带 .result 属性的自定义异常。"""
    result = {"partial": 1}


def test_manager_runner_exception_records_failed():
    """runner 抛 RuntimeError('boom') → failed + error 字符串。"""

    async def fake_runner():
        await asyncio.sleep(0.01)
        raise RuntimeError("boom")

    async def scenario():
        manager = TaskManager()
        record = manager.submit("hello", fake_runner)

        # 等任务结束。await handle 会重新抛异常（因为 _run 里我们没 raise，
        # 其实 handle 不会抛——但保险起见用 gather(return_exceptions=True)）
        await asyncio.gather(record.handle, return_exceptions=True)

        assert record.status == "failed"
        assert record.error == "RuntimeError: boom"
        assert record.result is None
        assert record.finished_at is not None
        assert record.started_at is not None

    asyncio.run(scenario())


def test_manager_runner_exception_preserves_partial_result():
    """异常对象带 .result 字典时，要把它保留到 record.result。"""

    async def fake_runner():
        await asyncio.sleep(0.01)
        raise _PartialError("partial fail")

    async def scenario():
        manager = TaskManager()
        record = manager.submit("hello", fake_runner)
        await asyncio.gather(record.handle, return_exceptions=True)

        assert record.status == "failed"
        assert record.error == "_PartialError: partial fail"
        assert record.result == {"partial": 1}

    asyncio.run(scenario())


def test_manager_runner_exception_without_result_attr():
    """普通异常没有 .result 属性 → record.result 保持 None，不会变怪东西。"""

    async def fake_runner():
        raise ValueError("no partial")

    async def scenario():
        manager = TaskManager()
        record = manager.submit("hello", fake_runner)
        await asyncio.gather(record.handle, return_exceptions=True)

        assert record.status == "failed"
        assert record.error == "ValueError: no partial"
        # 重点：不会变成 None 以外的怪东西
        assert record.result is None

    asyncio.run(scenario())


    # 14
def test_manager_cancel_running_task():
    async def scenario():
        manager = TaskManager()

        async def stuck_runner():
            await asyncio.Event().wait()      # 永远卡住，等取消

        record = manager.submit("stuck", stuck_runner)

        # 让 _run 有机会开始执行 → status 变 "running"
        await asyncio.sleep(0)

        record.handle.cancel()

        try:
            await record.handle
        except asyncio.CancelledError:
            pass

        assert record.status == "cancelled"
        assert record.started_at is not None
        assert record.finished_at is not None
        assert record.error is None           # 取消不算 error

    asyncio.run(scenario())   

def test_manager_cancel_before_start():
    async def scenario():
        manager = TaskManager()

        async def stuck_runner():
            await asyncio.Event().wait()

        record = manager.submit("stuck", stuck_runner)
        record.handle.cancel()                 # ← 没有 sleep(0)

        try:
            await record.handle
        except asyncio.CancelledError:
            pass

        # 先观察：此时 status 是什么？
        # _run 的协程体从没执行过，except 块根本没跑到
        # → status 仍是 "queued"，started_at / finished_at 都是 None

    asyncio.run(scenario())

#15 --------------------------
import asyncio
import time


def test_manager_wait_unknown_id():
    async def scenario():
        manager = TaskManager()
        result = await manager.wait("no-such-id", 1)
        assert result is None

    asyncio.run(scenario())


def test_manager_wait_returns_immediately_for_completed():
    async def scenario():
        manager = TaskManager()

        async def quick():
            return {"ok": True}

        record = manager.submit("q", quick)
        await asyncio.gather(record.handle, return_exceptions=True)
        assert record.status == "completed"

        t0 = time.monotonic()
        result = await manager.wait(record.task_id, 10)
        elapsed = time.monotonic() - t0

        assert result is record
        assert result.status == "completed"
        assert elapsed < 0.05           # 终态短路，不该真等 10 秒

    asyncio.run(scenario())


def test_manager_wait_timeout_zero_returns_immediately():
    async def scenario():
        manager = TaskManager()

        async def stuck():
            await asyncio.Event().wait()

        record = manager.submit("stuck", stuck)
        await asyncio.sleep(0)          # 让 _run 进入 running

        t0 = time.monotonic()
        result = await manager.wait(record.task_id, 0)
        elapsed = time.monotonic() - t0

        assert result is record
        assert result.status == "running"
        assert elapsed < 0.01

        record.handle.cancel()
        try:
            await record.handle
        except asyncio.CancelledError:
            pass

    asyncio.run(scenario())


def test_manager_wait_timeout_does_not_kill_task():
    """核心测试：超时后任务仍在跑，最终还能 await 到结果。"""
    async def scenario():
        manager = TaskManager()

        async def slow():
            await asyncio.sleep(0.1)
            return {"done": True}

        record = manager.submit("slow", slow)
        await asyncio.sleep(0)          # 进入 running

        t0 = time.monotonic()
        result = await manager.wait(record.task_id, 0.05)
        elapsed = time.monotonic() - t0

        assert result is record
        assert result.status == "running"        # ← shield 生效：任务没被杀
        assert 0.04 <= elapsed <= 0.3            # 大约等了 0.05 秒

        # 任务没死 → 继续 await 它，最终能拿到结果
        final = await record.handle
        assert final == {"done": True}
        assert record.status == "completed"

    asyncio.run(scenario())


def test_manager_wait_succeeds_when_task_finishes_in_time():
    async def scenario():
        manager = TaskManager()

        async def quick():
            await asyncio.sleep(0.02)
            return {"ok": 1}

        record = manager.submit("q", quick)
        result = await manager.wait(record.task_id, 1)

        assert result is record
        assert result.status == "completed"
        assert result.result == {"ok": 1}

    asyncio.run(scenario())