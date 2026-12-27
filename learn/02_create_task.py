import asyncio

async def work():
    print("work start")
    await asyncio.sleep(0.05)
    print("work end")
    return 42

async def main():
    t = asyncio.create_task(work())
    print("after create_task, done=", t.done())
    # await asyncio.sleep(0)      # 让事件循环跑一下
    print("after sleep(0), done=", t.done())
    await t
    print("result=", t.result(), "done=", t.done())

if __name__ == "__main__":
    asyncio.run(main())