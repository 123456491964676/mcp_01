"""后台任务管理：提交、查询、等待、取消以及结果回收。"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})


@dataclass
class TaskRecord:
    task_id: str
    prompt: str
    status: str = "queued"  # queued | running | completed | failed | cancelled
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    handle: asyncio.Task | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "task_id": self.task_id,
            "status": self.status,
            "prompt": self.prompt,
            "created_at": _iso(self.created_at),
        }
        if self.started_at:
            data["started_at"] = _iso(self.started_at)
        if self.finished_at:
            data["finished_at"] = _iso(self.finished_at)
        if self.started_at and self.finished_at:
            data["duration_seconds"] = round(self.finished_at - self.started_at, 2)
        if self.result is not None:
            data["result"] = self.result
        if self.error:
            data["error"] = self.error
        return data


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))


class TaskManager:
    """在同一个事件循环里跑后台 Agent 任务，并保留其状态。"""

    def __init__(self, max_keep: int = 100) -> None:
        self._tasks: dict[str, TaskRecord] = {}
        self._max_keep = max_keep

    def submit(self, prompt: str, runner: Callable[[], Awaitable[dict[str, Any]]]) -> TaskRecord:
        record = TaskRecord(task_id=uuid.uuid4().hex[:12], prompt=prompt)
        self._tasks[record.task_id] = record
        self._prune()
        record.handle = asyncio.create_task(self._run(record, runner), name=f"browser-agent-{record.task_id}")
        return record

    async def _run(self, record: TaskRecord, runner: Callable[[], Awaitable[dict[str, Any]]]) -> None:
        record.status = "running"
        record.started_at = time.time()
        try:
            record.result = await runner()
            record.status = "completed"
        except asyncio.CancelledError:
            record.status = "cancelled"
            raise
        except Exception as exc:  # Agent 运行失败不应让任务静默消失
            record.status = "failed"
            record.error = f"{type(exc).__name__}: {exc}"
            partial = getattr(exc, "result", None)  # 失败前已拿到的部分结果
            if isinstance(partial, dict):
                record.result = partial
        finally:
            record.finished_at = time.time()

    def get(self, task_id: str) -> TaskRecord | None:
        return self._tasks.get(task_id)

    def list(self, limit: int = 20) -> list[TaskRecord]:
        records = sorted(self._tasks.values(), key=lambda r: r.created_at, reverse=True)
        return records[: max(1, limit)]

    async def wait(self, task_id: str, timeout_seconds: float = 0) -> TaskRecord | None:
        """等待任务结束；timeout_seconds<=0 时立即返回当前快照。"""
        record = self._tasks.get(task_id)
        if record is None or record.handle is None or record.status in TERMINAL_STATES:
            return record
        if timeout_seconds <= 0:
            return record
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.shield(record.handle), timeout=timeout_seconds)
        return record

    async def cancel(self, task_id: str) -> TaskRecord | None:
        record = self._tasks.get(task_id)
        if record is None or record.status in TERMINAL_STATES:
            return record
        if record.handle is not None:
            record.handle.cancel()
            with contextlib.suppress(BaseException):
                await record.handle
        record.status = "cancelled"
        record.finished_at = record.finished_at or time.time()
        return record

    def _prune(self) -> None:
        """只保留最近 max_keep 条已结束任务，避免长期运行的进程无界增长。"""
        if len(self._tasks) <= self._max_keep:
            return
        finished = [r for r in self._tasks.values() if r.status in TERMINAL_STATES]
        finished.sort(key=lambda r: r.created_at)
        for record in finished[: len(self._tasks) - self._max_keep]:
            self._tasks.pop(record.task_id, None)