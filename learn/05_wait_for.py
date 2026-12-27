import asyncio
import time


async def slow_work():
    await asyncio.sleep(0.2)
    return "done"


async def main():
    # 先创建任务
    task = asyncio.create_task(slow_work())

    # 记录开始时间（monotonic 专门用来测耗时，不受系统时间修改影响）
    start = time.monotonic()

    try:
        # 最多等 0.05 秒；超时会取消 task 并抛 TimeoutError
        result = await asyncio.wait_for(task, timeout=0.05)
        print("result:", result)
    except asyncio.TimeoutError:
        elapsed = time.monotonic() - start
        print(f"捕获到 TimeoutError，实际等待约 {elapsed:.3f} 秒")

    # 因为直接把 task 传给了 wait_for，超时时它被取消了
    print("task.done():", task.done())
    print("task.cancelled():", task.cancelled())


if __name__ == "__main__":
    asyncio.run(main())