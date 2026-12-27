import asyncio


# 实验1：正常返回一个字典
async def task_ok():
    await asyncio.sleep(0.01)
    return {"ok": True}


# 实验2：抛异常
async def task_fail():
    await asyncio.sleep(0.01)
    raise ValueError("boom")


# 实验3：长时间睡眠，等着被取消
async def task_long():
    await asyncio.sleep(10)
    return "如果没被取消，才会返回这个"


async def main():
    print("=== 实验 1：正常返回 ===")
    t1 = asyncio.create_task(task_ok())
    res = await t1                 # await 拿到返回值
    print("await 得到:", res)
    print("task.result() 得到:", t1.result())  # 已经结束，可以再取一次结果
    print("t1.done():", t1.done(), "t1.cancelled():", t1.cancelled())

    print("\n=== 实验 2：抛异常 ===")
    t2 = asyncio.create_task(task_fail())
    try:
        await t2                   # await 会把任务内部的异常重新抛出来
    except ValueError as e:
        print("捕获到异常类型:", type(e).__name__)
        print("异常信息:", e)

    print("\n=== 实验 3：取消任务 ===")
    t3 = asyncio.create_task(task_long())

    # 让 t3 先跑起来，进入 sleep(10) 挂起状态
    await asyncio.sleep(0)
    print("取消前 -> done:", t3.done(), "cancelled:", t3.cancelled())

    # cancel() 本质是往任务内部扔一个 CancelledError
    t3.cancel()

    try:
        await t3
    except asyncio.CancelledError:
        print("捕获到 CancelledError：任务已被取消")

    print("取消后 -> done:", t3.done(), "cancelled:", t3.cancelled())  # 应为 True


if __name__ == "__main__":
    asyncio.run(main())