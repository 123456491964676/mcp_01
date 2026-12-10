"""FastMCP Server：通过 CDP 接管已启动的 Chrome，用 browser-use 1.x 执行浏览器任务。

对 MCP 客户端暴露：
- run_browser_agent：执行任务（可前台等待，也可投递为后台任务）
- get_task / list_tasks / cancel_task：后台任务的查询与取消
"""

from __future__ import annotations

import argparse
import asyncio
import os
from functools import partial
from typing import Annotated, Any

from fastmcp import FastMCP
from dotenv import find_dotenv, load_dotenv
from pydantic import Field

from .llm import PROVIDERS, build_llm
from .tasks import TaskManager

load_dotenv(find_dotenv(usecwd=True))  # 允许把 Key、CDP 地址放在工作目录的 .env

DEFAULT_CDP_URL = os.getenv("BROWSER_USE_CDP_URL", "http://127.0.0.1:9222")
DEFAULT_PROVIDER = os.getenv("BROWSER_USE_LLM_PROVIDER", "openai")
MAX_CONCURRENCY = max(1, int(os.getenv("BROWSER_USE_MAX_CONCURRENCY", "1")))

mcp = FastMCP(
    name="browser-use",
    instructions=(
        "用自然语言驱动浏览器。默认通过 CDP 接管本地已开 --remote-debugging-port 的 Chrome，"
        "不会关闭用户浏览器。长任务传 background=true 拿 task_id，再用 get_task 轮询结果。"
    ),
)

_tasks = TaskManager()
_slots: asyncio.Semaphore | None = None


def _semaphore() -> asyncio.Semaphore:
    """同一个 CDP 端点并发跑多个 Agent 容易互相抢标签页，默认串行。"""
    global _slots
    if _slots is None:
        _slots = asyncio.Semaphore(MAX_CONCURRENCY)
    return _slots


class AgentRunError(RuntimeError):
    """Agent 返回了非 completed 的结果（error / timeout / max_steps），附带已产出的部分信息。"""

    def __init__(self, summary: dict[str, Any]) -> None:
        errors = summary.get("errors") or []
        super().__init__(errors[0] if errors else f"Agent 未完成，status={summary['status']}")
        self.result = summary


async def _run_agent(
    task: str,
    cdp_url: str,
    llm: Any,
    max_steps: int,
    timeout_seconds: float,
) -> dict[str, Any]:
    from browser_use import Agent, Browser

    async with _semaphore():
        # browser-use 1.x：一个运行中的 Agent 独占一个 Browser；run() 结束时会自动断开 CDP 连接
        browser = Browser(cdp_url=cdp_url)
        agent = Agent(task=task, llm=llm, browser=browser)
        history = await agent.run(max_steps=max_steps, timeout=timeout_seconds)
        summary = _summarize(history)
        if history.status != "completed":
            # run() 自己处理了失败，不会抛异常；这里转成失败状态，避免把 error 当成成功
            raise AgentRunError(summary)
        return summary


def _summarize(history: Any) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "status": history.status,  # completed | timeout | max_steps | error
        "success": history.is_successful(),
        "final_result": history.final_result(),
        "steps": history.number_of_steps(),
        "duration_seconds": round(history.total_duration_seconds(), 2),
        "cost_usd": history.cost_usd,
    }
    errors = history.errors()
    if errors:
        summary["errors"] = errors
    structured = history.structured_output
    if structured is not None:
        summary["structured_output"] = (
            structured.model_dump() if hasattr(structured, "model_dump") else structured
        )
    downloads = [str(path) for path in history.downloads]
    if downloads:
        summary["downloads"] = downloads
    return summary


@mcp.tool
async def run_browser_agent(
    task: Annotated[str, Field(description="要完成的浏览器任务，用自然语言描述，例如“打开 example.com 并把标题带回来”")],
    cdp_url: Annotated[
        str, Field(description="现有 Chrome 的 CDP 地址，需先以 --remote-debugging-port=9222 启动")
    ] = DEFAULT_CDP_URL,
    llm_provider: Annotated[
        str, Field(description=f"LLM 厂商：{', '.join(PROVIDERS)}")
    ] = DEFAULT_PROVIDER,
    model: Annotated[str | None, Field(description="模型名，留空则用该 provider 的默认模型")] = None,
    api_key: Annotated[str | None, Field(description="API Key，留空则读对应环境变量")] = None,
    base_url: Annotated[str | None, Field(description="自定义 OpenAI 兼容端点，留空则用 provider 默认")] = None,
    max_steps: Annotated[int, Field(ge=1, le=500, description="最多模型请求步数")] = 50,
    timeout_seconds: Annotated[float, Field(gt=0, description="Agent 循环的超时时间（秒），不含启动/关闭浏览器")] = 900,
    background: Annotated[bool, Field(description="true 时立即返回 task_id，用 get_task 轮询结果")] = False,
) -> dict[str, Any]:
    """在现有 Chrome 上运行 browser-use Agent 完成任务。

    background=false（默认）阻塞到任务结束并直接返回结果；background=true 只投递任务，
    随后用 get_task 查询状态与结果。每个任务独占一个 Browser 连接，不会关闭用户自己的 Chrome。
    """
    prompt = (task or "").strip()
    if not prompt:
        raise ValueError("task 不能为空")

    # 先构造 LLM：缺 Key / provider 写错时立刻失败，而不是留到后台任务里才炸
    llm = build_llm(provider=llm_provider, model=model, api_key=api_key, base_url=base_url)
    runner = partial(_run_agent, prompt, cdp_url or DEFAULT_CDP_URL, llm, max_steps, timeout_seconds)
    record = _tasks.submit(prompt, runner)

    if background:
        return {
            "task_id": record.task_id,
            "status": record.status,
            "next": f"用 get_task(task_id='{record.task_id}', wait_seconds=60) 轮询结果",
        }

    await record.handle
    return record.snapshot()


@mcp.tool
async def get_task(
    task_id: Annotated[str, Field(description="run_browser_agent 返回的 task_id")],
    wait_seconds: Annotated[float, Field(ge=0, description="最多阻塞等待多少秒；0 表示只取当前状态")] = 0,
) -> dict[str, Any]:
    """查询任务状态；wait_seconds>0 时等到任务结束或超时再返回。"""
    record = await _tasks.wait(task_id, wait_seconds)
    if record is None:
        return {"task_id": task_id, "status": "not_found"}
    return record.snapshot()


@mcp.tool
def list_tasks(
    limit: Annotated[int, Field(ge=1, le=100, description="返回最近多少条任务")] = 20,
) -> list[dict[str, Any]]:
    """按时间倒序列出最近的浏览器任务。"""
    return [record.snapshot() for record in _tasks.list(limit)]


@mcp.tool
async def cancel_task(
    task_id: Annotated[str, Field(description="要取消的 task_id")],
) -> dict[str, Any]:
    """取消排队中或运行中的任务。"""
    record = await _tasks.cancel(task_id)
    if record is None:
        return {"task_id": task_id, "status": "not_found"}
    return record.snapshot()


def main() -> None:
    parser = argparse.ArgumentParser(description="browser-use MCP server")
    parser.add_argument(
        "--transport",
        default=os.getenv("BROWSER_USE_MCP_TRANSPORT", "stdio"),
        choices=["stdio", "http", "sse"],
    )
    parser.add_argument("--host", default=os.getenv("BROWSER_USE_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("BROWSER_USE_MCP_PORT", "8765")))
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    main()