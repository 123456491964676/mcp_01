import asyncio


async def worker():
    await asyncio.sleep(0.2)
    return "done"


async def cancellable_worker():
    try:
        print("cancellable_worker: start sleeping")
        await asyncio.sleep(10)
    except asyncio.CancelledError:
        print("caught cancel")
        raise
    finally:
        print("finally runs")


async def main():
    print("=== 实验 1：shield 保护任务不被超时误杀 ===")
    task = asyncio.create_task(worker())

    try:
        # 用 shield 包一层：外层等待超时被取消，但里面的 task 不受影响
        await asyncio.wait_for(asyncio.shield(task), timeout=0.05)
    except asyncio.TimeoutError:
        print("外层等待超时（TimeoutError），但里面的 task 还在跑")

    print("超时后 -> task.done():", task.done())        # False
    print("超时后 -> task.cancelled():", task.cancelled())  # False

    # 继续等里面那个任务自然跑完
    result = await task
    print("最终拿到结果:", result)
    print("结束后 -> task.done():", task.done())        # True

    print("\n=== 实验 2：CancelledError 与 finally ===")
    c_task = asyncio.create_task(cancellable_worker())

    # 让 c_task 先跑起来，进入 sleep(10)
    await asyncio.sleep(0)

    # 取消它
    c_task.cancel()

    try:
        await c_task
    except asyncio.CancelledError:
        print("main 捕获到 CancelledError：任务确实被取消了")

    print("c_task.cancelled():", c_task.cancelled())    # True


if __name__ == "__main__":
    asyncio.run(main())