import asyncio
import time

T0 = time.monotonic()

def log(who, msg):
    print(f"[{time.monotonic() - T0:5.2f}s] {who:8s} {msg}")

async def hh():
    print("hh")
    await asyncio.sleep(0.03)
    print("hh end")


async def worker():
    """被 await 的那个 Task：内部两次让出。"""
    log("worker", "start")
    await asyncio.sleep(2)
    log("worker", "after sleep 1")
    await asyncio.sleep(2)
    log("worker", "after sleep 2")
    return "done"


async def other():
    """另一个独立 task，证明事件循环期间在调度别人。"""
    for i in range(6):
        await asyncio.sleep(0.1)
        log("other", f"tick {i}")


async def scenario():
    log("scenario", "submit worker")
    task = asyncio.create_task(worker(), name="worker")

    task2 = asyncio.create_task(other(), name="other")   # 也放一个别的 task

    await hh()

    log("scenario", "await task  ← 挂起，等 worker 完全结束")
    result = await task
    log("scenario", f"resumed! result={result!r}  ← 只在此刻被唤醒")
    

    # await task2
    # await other()

asyncio.run(scenario())