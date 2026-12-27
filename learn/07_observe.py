import asyncio

from tasks import TaskManager


async def fake_runner():
    await asyncio.sleep(0.05)
    return {"ok": True}


async def failing_runner():
    await asyncio.sleep(0.01)
    raise ValueError("boom")


async def blocking_runner():
    # 永远等下去，直到被 cancel
    await asyncio.Event().wait()


def show(label, record):
    # snapshot() 可能是 dict 也可能是对象，直接打印最直观
    print(f"[{label}] {record.snapshot()}")


async def main():
    manager = TaskManager()

    print("=== 1. 正常任务：queued -> running -> completed ===")
    record = manager.submit("demo", fake_runner)
    show("提交后立刻", record)

    await asyncio.sleep(0.01)
    show("0.01s 后", record)

    await manager.wait(record.task_id, timeout_seconds=1)
    show("wait 完成后", record)

    print("\n=== 2. 失败任务：failed 和 error ===")
    fail_record = manager.submit("fail-demo", failing_runner)
    show("提交后立刻", fail_record)

    await asyncio.sleep(0.01)
    show("0.01s 后", fail_record)

    try:
        await manager.wait(fail_record.task_id, timeout_seconds=1)
    except Exception as e:
        print(f"[wait 抛出] {type(e).__name__}: {e}")
    show("wait 之后", fail_record)

    print("\n=== 3. 取消任务：running -> cancelled ===")
    cancel_record = manager.submit("cancel-demo", blocking_runner)
    show("提交后立刻", cancel_record)

    await asyncio.sleep(0.01)
    show("0.01s 后", cancel_record)

    await manager.cancel(cancel_record.task_id)
    show("cancel 之后", cancel_record)


if __name__ == "__main__":
    asyncio.run(main())