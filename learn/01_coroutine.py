import asyncio

async def say(msg):
    print("A")
    await asyncio.sleep(0.2)
    print("C")

async def main():
    task = asyncio.create_task(say("A"))
    await asyncio.sleep(0.1)
    print("B")
    await task

if __name__ == "__main__":
    asyncio.run(main())