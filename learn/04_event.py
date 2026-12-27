import asyncio

event = asyncio.Event()

async def worker() -> str:
    print("start")
    await event.wait()
    # print("finished")

    return "finished"

async def main():
    t1 = asyncio.create_task(worker())
    await asyncio.sleep(0)
    print("t1.done = ",t1.done())
    event.set()
    await t1
    # print("t1.done = ",t1.done())
    print(f"t1.done = {t1.done()}, t1.result = {t1.result()}")

if __name__ == "__main__":
    asyncio.run(main())