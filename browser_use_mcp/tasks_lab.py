"""Task records used by the async task lab.

Only the dataclass and terminal-state constant live here for now;
the rest of the lab will grow in later issues.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
import contextlib

TERMINAL_STATES: frozenset[str] = frozenset({"completed", "failed", "cancelled"})

def _iso(ts: float) -> str:
    """把 float 时间戳格式化成 ISO 8601 字符串（本地时区）。"""
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))

@dataclass
class TaskRecord:
    task_id: str
    prompt: str
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    handle: asyncio.Task | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, Any]:
        """返回给 LLM / MCP 工具看的 JSON 友好字典。

        规则：
        - 时间字段统一转成 ISO 字符串；
        - 未发生/未赋值的字段直接不出现（而不是出现 None）；
        - duration_seconds 只在 started_at 与 finished_at 都有时计算；
        - result 用 `is not None` 判断，避免漏掉空字典 {}；
        - error 用 `if self.error:` 判断（空字符串不算错误）。
        """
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

class TaskManager:
    """内存里的任务容器。

    v1 只负责「创建记录 / 查询 / 列表」，不启动后台协程。
    后续 Issue 会给 submit 加上 asyncio.create_task 等逻辑。
    """

    def __init__(self, max_keep: int = 100) -> None:
        # dict 当存储：task_id -> TaskRecord；插入顺序 = 提交顺序
        self._tasks: dict[str, TaskRecord] = {}
        # v1 先存着，后面 Issue 会用它在数量超限时淘汰旧记录
        self._max_keep = max_keep

    def submit(self, prompt: str, runner: Any) -> TaskRecord:
        """提交一个任务（v1：只创建记录，不启动协程）。

        runner 参数先收下但这一步还不用它 —— 是为了把接口形状
        先定下来，后续 Issue 在方法内部接上 asyncio.create_task。
        """
        task_id = uuid.uuid4().hex[:12]
        record = TaskRecord(task_id=task_id, prompt=prompt)
        self._tasks[task_id] = record
        record.handle = asyncio.create_task(
            self._run(record, runner),
            name=f"browser-agent-{record.task_id}"
        )
        return record

    def get(self, task_id: str) -> TaskRecord | None:
        """按 id 拿记录；不存在返回 None（不抛 KeyError）。"""
        return self._tasks.get(task_id)

    def list(self, limit: int = 20) -> list[TaskRecord]:
        """最新的在前，最多返回 limit 条（至少 1 条）。

        注意：不修改 self._tasks 的插入顺序，只对 values() 的
        副本排序后切片。
        """
        ordered = sorted(
            self._tasks.values(),
            key=lambda r: r.created_at,
            reverse=True,
        )
        return ordered[: max(1, limit)]
    
    # async def _run(self, record: TaskRecord, runner: Any) -> None:

    #     record.status = "running"
    #     record.started_at = time.time()
    #     try:
    #         record.result = await runner()
    #         record.status = "completed"
    #     finally:
    #         record.finished_at = time.time()
    
    # async def _run(self, record: TaskRecord, runner: Any) -> None:
    #     """后台协程：把 record 的状态从 queued 推到 completed / failed。

    #     Issue 13 加入失败路径；取消分支在下一个 Issue 补。
    #     异常被「吞掉并记录到 record.error」，不会让后台 Task 带着异常结束。
    #     """
    #     record.status = "running"
    #     record.started_at = time.time()
    #     try:
    #         record.result = await runner()
    #         record.status = "completed"
    #     except Exception as exc:
    #         record.status = "failed"
    #         record.error = f"{type(exc).__name__}: {exc}"
    #         partial = getattr(exc, "result", None)
    #         if isinstance(partial, dict):
    #             record.result = partial
    #     finally:
    #         record.finished_at = time.time()
    async def _run(self, record: TaskRecord, runner: Any) -> None:
        """后台协程：把 record 的状态从 queued 推到 completed / failed / cancelled。

        异常被「吞掉并记录到 record.error」；取消则记录后重新抛出，
        让调用方能感知到取消。
        """
        record.status = "running"
        record.started_at = time.time()
        try:
            record.result = await runner()
            record.status = "completed"
        except asyncio.CancelledError:
            record.status = "cancelled"
            raise
        except Exception as exc:
            record.status = "failed"
            record.error = f"{type(exc).__name__}: {exc}"
            partial = getattr(exc, "result", None)
            if isinstance(partial, dict):
                record.result = partial
        finally:
            record.finished_at = time.time()
    
    async def wait(
        self,
        task_id: str,
        timeout_seconds: float = 0,
    ) -> TaskRecord | None:
        """等待任务结束，最多等 timeout_seconds 秒。

        - 记录不存在 / 没句柄 / 已终态 → 立即返回当前记录
        - timeout_seconds <= 0 → 不等，立即返回当前记录
        - 否则用 wait_for + shield 等；超时不杀任务、不抛异常
        """
        record = self._tasks.get(task_id)
        if record is None or record.handle is None or record.status in TERMINAL_STATES:
            return record
        if timeout_seconds <= 0:
            return record
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(
                asyncio.shield(record.handle),
                timeout=timeout_seconds,
            )
        return record    