# 读懂并手写 `browser_use_mcp/tasks.py`

这份清单是专门给你补基础的：**不直接改现有 `tasks.py`**，而是从 asyncio 零基础开始，一点一点把 `tasks.py` 重新写出来。

写完之后你会：

- 知道 `tasks.py` 每一行在干什么；
- 能手写一个「提交后台任务 → 查状态 → 等待 → 取消 → 清理」的小型任务管理器；
- 再回去做 `ISSUES.md` 里的持久化改造时，不会被 `async` / `Task` / `CancelledError` 卡住。

---

## 怎么用这份清单

### 两个文件

| 文件 | 用途 |
|---|---|
| `browser_use_mcp/tasks_lab.py` | 你的练习实现，从空文件开始，每个 Issue 加一点 |
| `tests/test_tasks_lab.py` | 对应测试，每个 Issue 加一点 |

另外会有一个临时实验目录 `learn/`，放 asyncio 小实验，跑完可以留着也可以删。

### 每个 Issue 的固定动作

1. 读「这一节讲什么」和「先跑个小实验」。
2. 在 `learn/` 写 10~20 行实验代码，观察输出。
3. 在 `tasks_lab.py` 写这一小步。
4. 在 `tests/test_tasks_lab.py` 加测试。
5. 跑：

```bash
scripts/test.sh -q
```

6. 一个 Issue 一个 commit。

### 两个重要约定

- **Issue 1–17 不要改 `browser_use_mcp/tasks.py`**。它是生产代码，服务器和旧测试都在用；练手只在 `tasks_lab.py` 里写。
- 写异步测试统一用 `asyncio.run(...)` 包起来，不需要安装 pytest-asyncio。

---

## 先看全貌：`tasks.py` 是干什么的

想象一个「跑腿公司」：

- 老板（`server.py`）把一件跑腿任务交给你，**不想原地等**，只想要一个单号：这就是 `submit()`。
- 你给任务建一张记录卡（`TaskRecord`），状态从 `queued` 变成 `running`，做完变 `completed`，出错变 `failed`，被取消变 `cancelled`。
- 老板拿单号来问「现在怎么样」：`get()` / `list()`。
- 老板说「我最多等你 60 秒」：`wait()`。
- 老板说「别跑了」：`cancel()`。
- 旧记录太多会占内存，只保留最近 `max_keep` 条：`_prune()`。

状态机：

```
submit()
   │
   ▼
 queued ──开始执行──▶ running ──成功──▶ completed
                         │
                         ├──抛异常──▶ failed
                         │
                         └──被取消──▶ cancelled
```

五个状态里，`completed / failed / cancelled` 是终点，不会再去别的状态。代码里对应 `TERMINAL_STATES`。

### 现有 `tasks.py` 阅读地图

| 代码位置 | 内容 | 对应 Issue |
|---|---|---|
| 顶部 import + `TERMINAL_STATES` | 依赖与终态集合 | Issue 1、9 |
| `TaskRecord` | 任务记录的数据结构 + 默认值 | Issue 9 |
| `TaskRecord.snapshot()`、`_iso()` | 对外输出格式 | Issue 10 |
| `TaskManager.__init__`、`submit` | 创建任务、启动后台协程 | Issue 11、12 |
| `TaskManager._run` | 真正执行任务，处理成功/失败/取消 | Issue 12–14 |
| `TaskManager.get`、`list` | 查询任务 | Issue 11 |
| `TaskManager.wait` | 等待任务结束或超时 | Issue 15 |
| `TaskManager.cancel` | 取消任务 | Issue 16 |
| `TaskManager._prune` | 清理旧记录 | Issue 17 |

---

## Issue 1 — 先读一遍，写下状态机（不改代码）

**目标**：不用逐字看懂，先知道每个函数负责什么。

**步骤**
- [ ] 打开 `browser_use_mcp/tasks.py`，对照上面的「阅读地图」标出 7 个部分
- [ ] 在 `learn/notes.md` 用自己的话回答 5 个问题：
  1. 一条任务记录是哪几个函数在改 `status`？
  2. 为什么 `submit()` 不直接 `await runner()`？
  3. `get()` 和 `wait()` 有什么区别？
  4. 取消任务时，`cancel()` 和 `_run()` 分别做了什么？
  5. `_prune()` 会删掉还在运行的任务吗？
- [ ] 把状态机画在 `learn/notes.md` 里（用文字箭头也行）

**验收**：你能不看代码说出「submit 建记录并丢到后台，_run 改状态，wait 最多等一会儿，cancel 叫停」。

**Commit**：`docs(learn): map tasks.py responsibilities`

---

## Issue 2 — asyncio 入门：coroutine、`await`、`asyncio.run`

**这一节讲什么**

- `async def f(): ...` 定义的不是普通函数，调用它不会立刻执行函数体，而是返回一个 **协程对象**。
- `await`：把协程交给事件循环执行，并等它结束。
- `asyncio.run(main())`：启动事件循环，跑完 `main()` 后关闭。

**小实验**：新建 `learn/01_coroutine.py`，让它输出下面这个顺序：

```
A
B
C
```

要求：
- 定义一个 `async def say(msg)`，里面先 `print("A")`，再 `await asyncio.sleep(0.01)`，再 `print("C")`；
- `main()` 里先 `print("B")`？注意顺序要让最终输出是 `A → B → C`，需要想想 `await` 的位置。

提示：协程只有被 `await` 时才会开始执行；`await asyncio.sleep(...)` 期间事件循环可以去做别的事。

**完成标准**
- 写成脚本，用下面的命令运行：

```bash
env -u LD_PRELOAD -u LD_LIBRARY_PATH PYTHONPATH=. .venv/bin/python learn/01_coroutine.py
```

- 输出顺序是 `A B C`
- 你能解释：为什么 `async def` 函数直接调用后 `print` 不出现。

**学习点**：协程对象、事件循环、`await` 的「让出控制权」、`asyncio.sleep` 和 `time.sleep` 的区别（后者会卡住整个事件循环）。

**Commit**：`learn: practice coroutine and await`

---

## Issue 3 — `asyncio.create_task`：后台跑，以及 `Task` 对象

**这一节讲什么**

`await f()` 会等到 `f` 结束才继续；但 `submit()` 不想等，它要「交出去就返回」。这就是 `asyncio.create_task()` 的用途：

- `task = asyncio.create_task(coro())`：把协程交给事件循环，**立即返回一个 `Task` 对象**，不会马上执行协程体。
- 只有等当前代码 `await` 让出控制权，任务才会真正开始跑。
- `task.done()` 看是否结束；`await task` 等它结束；`task.result()` 取返回值。

**小实验**：`learn/02_create_task.py`

要求实现并观察：

```python
async def work():
    print("work start")
    await asyncio.sleep(0.05)
    print("work end")
    return 42

async def main():
    t = asyncio.create_task(work())
    print("after create_task, done=", t.done())
    await asyncio.sleep(0)      # 让事件循环跑一下
    print("after sleep(0), done=", t.done())
    await t
    print("result=", t.result(), "done=", t.done())
```

运行后观察输出顺序；再试一次把 `await asyncio.sleep(0)` 删掉，看看 `done` 什么时候变。

**学习点**
- 为什么 `submit()` 里用 `create_task` 而不是 `await self._run(...)`：前者立刻返回 `task_id`，后者会卡住调用方。
- 为什么 `submit()` 返回瞬间状态还是 `queued`，而不是 `running`：任务还没被事件循环调度到。

**验收**：实验能跑出预期输出；能回答「`create_task` 之后不 `await`，任务会执行吗？」

**Commit**：`learn: practice asyncio.create_task`

---

## Issue 4 — Task 的返回值、异常与取消

**这一节讲什么**

一个 `Task` 有三种结束方式：

1. 正常返回 → `task.result()` 得到返回值；
2. 抛异常 → `await task` 或 `task.result()` 会重新抛出这个异常；
3. 被取消 → `await task` 抛 `asyncio.CancelledError`。

**小实验**：`learn/03_task_result.py`，分别写三个小任务验证：

- 一个返回 `{"ok": True}` 的任务：`await` 后尝试 `task.result()`；
- 一个 `raise ValueError("boom")` 的任务：捕获 `await task` 的异常，打印异常类型和信息；
- 一个 `await asyncio.sleep(10)` 的任务：先 `task.cancel()`，再 `await` 它，捕获 `CancelledError`，打印 `task.cancelled()` 的结果（应为 `True`）。

**学习点**
- 为什么 `await task` 能把异常抛回给调用方；
- `CancelledError` 不是普通异常，不能指望 `except Exception` 捕获（它继承自 `BaseException`）；
- 被取消的任务 `task.cancelled()` 是 `True`。

**验收**：三段实验都能跑通；知道取消一个 `Task` 意味着「往它内部抛一个 `CancelledError`」。

**Commit**：`learn: practice Task result, exception, cancel`

---

## Issue 5 — `asyncio.Event`：让任务停住，再手动放行

**这一节讲什么**

测试异步代码时，经常需要「让任务停在中间，等我检查完状态再继续」。`asyncio.Event` 就是一个开关：

- `event = asyncio.Event()`：默认是「关」的；
- `await event.wait()`：如果关着，就一直等；如果开着，立刻通过；
- `event.set()`：打开开关，所有正在等 `wait()` 的任务被唤醒。

**小实验**：`learn/04_event.py`

写一个 worker 协程：先打印 `start`，然后 `await event.wait()`，最后返回 `"finished"`。

在 `main()` 里：
1. `create_task(worker())`；
2. `await asyncio.sleep(0)` 让 worker 跑到 `event.wait()`；
3. 打印 `task.done()`（应为 `False`）；
4. `event.set()`；
5. `await task`，打印结果。

**学习点**
- 为什么测试里不能 `time.sleep(0.1)` 碰运气，而要用 `Event` 精确控制时序；
- 后面写 `_run` 测试成功路径、取消路径都会用到它。

**验收**：实验输出符合预期；你能说出 `await asyncio.sleep(0)` 在这一步的作用。

**Commit**：`learn: practice asyncio.Event`

---

## Issue 6 — `asyncio.wait_for`：等待超时

**这一节讲什么**

`await asyncio.wait_for(coro, timeout)`：最多等 `timeout` 秒；超时会抛 `asyncio.TimeoutError`。

注意一个关键副作用：**`wait_for` 超时时会取消传给它的那个协程/任务**。

**小实验**：`learn/05_wait_for.py`

- 一个任务 `await asyncio.sleep(0.2)` 后返回 `"done"`；
- 先用 `timeout=0.05` 等它，捕获 `TimeoutError`，打印；
- 再检查 `task.cancelled()`（如果是把 `task` 直接传给 `wait_for`，应为 `True`）；
- 用 `time.monotonic()` 测一下实际等待了大约 0.05 秒，而不是 0.2 秒。

**学习点**
- `wait_for` 超时会取消任务 —— 这在实际业务里可能不是你想要的（比如 `get_task(wait_seconds=60)` 超时，不应该把浏览器任务杀掉）；
- 这个问题由下一个 Issue 的 `asyncio.shield` 解决。

**验收**：实验输出里捕获到 `TimeoutError`，且任务被取消、耗时约 0.05 秒。

**Commit**：`learn: practice asyncio.wait_for timeout`

---

## Issue 7 — `asyncio.shield` 与 `CancelledError`

**这一节讲什么**

`asyncio.shield(task)` 返回一个「保护层」：取消这个保护层，不会取消里面的 `task`。

所以正确写法是：

```python
await asyncio.wait_for(asyncio.shield(task), timeout=0.05)
```

超时后：
- `wait_for` 抛 `TimeoutError`；
- 被取消的是外层 shield 包装，**里面的 `task` 继续运行**。

**小实验**：`learn/06_shield.py`

重复 Issue 6 的实验，但这次写成：

- `task = asyncio.create_task(worker())`；
- `try: await asyncio.wait_for(asyncio.shield(task), timeout=0.05)`；
- `except asyncio.TimeoutError:` 打印提示；
- 检查 `task.done()` / `task.cancelled()`（应仍为 `False`）；
- 再 `await task`，确认它最终返回 `"done"`。

再实验一个小点：一个任务里写：

```python
try:
    await asyncio.sleep(10)
except asyncio.CancelledError:
    print("caught cancel")
    raise
finally:
    print("finally runs")
```

取消它，观察 `caught cancel` 和 `finally runs` 都会打印。这对应 `_run` 里的取消分支。

**学习点**
- `shield` 保护后台任务不被等待方的超时误杀；
- `CancelledError` 被 `except` 捕获后如果要继续传播，必须 `raise`；
- `finally` 无论正常、异常还是取消都会执行。

**验收**：实验能看到超时后任务还在跑，最后正常结束；取消实验能看到 `finally runs`。

**Commit**：`learn: practice shield and CancelledError`

---

## Issue 8 — 观察现有 `TaskManager` 的行为

**目标**：在动手写之前，先用现有 `tasks.py` 跑一遍，建立直觉。

**要改的文件**
- `learn/07_observe.py`（新建，不改生产代码）

**步骤**
- [ ] 写一个 `async def fake_runner()`：`await asyncio.sleep(0.05)`，最后返回 `{"ok": True}`
- [ ] 在 `asyncio.run` 里：
  1. `manager = TaskManager()`
  2. `record = manager.submit("demo", fake_runner)`
  3. 立刻 `print(record.snapshot())`（看 `status`）
  4. `await asyncio.sleep(0.01)` 后打印 `snapshot()`（看 `running`）
  5. `await manager.wait(record.task_id, timeout_seconds=1)` 后打印（看 `completed`、`result`、`duration_seconds`）
- [ ] 再提交一个会抛异常的 runner，观察 `failed` 和 `error`
- [ ] 再提交一个卡在 `asyncio.Event().wait()` 的任务，等它 `running` 后调用 `await manager.cancel(task_id)`，观察 `cancelled`

运行：

```bash
env -u LD_PRELOAD -u LD_LIBRARY_PATH PYTHONPATH=. .venv/bin/python learn/07_observe.py
```

**学习点**：你会看到 `submit` 之后状态不是立刻 `running`，以及 `snapshot()` 里字段什么时候出现。

**验收**：脚本能打印出任务从 `queued → running → completed` 以及失败、取消的完整过程。

**Commit**：`learn: observe current TaskManager behavior`

---

## Issue 9 — 写 `TaskRecord`：dataclass 与默认值

**目标**：新建 `browser_use_mcp/tasks_lab.py`，先只写常量、`TaskRecord` 和必要的 import。

**这一节讲什么**

```python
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
```

逐点解释：
- `@dataclass`：自动生成 `__init__`、`__repr__`、`__eq__`，不用手写一堆 `self.x = x`。
- 没有默认值的字段（`task_id`、`prompt`）必须写在前面；有默认值的写后面。
- `field(default_factory=time.time)`：每个实例创建时调用一次 `time.time()` 得到**新的**当前时间；不能写成 `created_at: float = time.time()`（那会在模块导入时只算一次，所有任务时间相同）。
- `str | None`：Python 3.10+ 的类型标注，表示「字符串或者 None」。
- `handle: asyncio.Task | None`：运行时协程句柄，不参与 `repr`（`repr=False` 避免打印时出现一大串 `Task` 对象）。
- `TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})`：判断「是不是已经结束」的常量集合；`frozenset` 不可变。

**步骤**
- [ ] 新建 `browser_use_mcp/tasks_lab.py`，写顶部 import（`asyncio` / `time` / `dataclasses` / `typing` 后面会用到什么写什么）和 `TERMINAL_STATES`
- [ ] 写 `TaskRecord`，字段与现有 `tasks.py` 完全一致
- [ ] 新建 `tests/test_tasks_lab.py`，测试：
  - `TaskRecord(task_id="a", prompt="hi")` 默认 `status == "queued"`、`created_at` 是 float、其余为 `None`
  - 连续创建两个记录，`created_at` 不同（或至少是合理的时间戳）
  - `"completed" in TERMINAL_STATES` 为真，`"queued"` 不为真

**学习点**：dataclass、默认值与 `default_factory` 的区别、类型标注只是提示不参与运行、`repr=False`。

**常见坑**
- 字段顺序写错会报 `TypeError: non-default argument follows default argument`。
- 不要漏掉 `field` 的导入。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): add TaskRecord dataclass`

---

## Issue 10 — `_iso()` 与 `TaskRecord.snapshot()`

**目标**：实现「把记录变成对外展示的字典」。

**这一节讲什么**

`TaskRecord` 是内部数据；`snapshot()` 是给 LLM / MCP 工具看的 JSON 友好字典：

- 内部时间戳是 `float`，展示成 ISO 字符串：`time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))`
- 字段是**按需出现**的：还没 `started_at` 就不输出 `started_at`；没有 `error` 就不输出 `error`
- `duration_seconds` 只在 `started_at` 和 `finished_at` 都存在时计算，保留 2 位小数
- `result is not None` 才输出 `result`（注意 `{}` 也要输出，所以不能写 `if self.result:`）

**步骤**
- [ ] 在 `tasks_lab.py` 写 `_iso(ts: float) -> str`
- [ ] 在 `TaskRecord` 里写 `snapshot(self) -> dict[str, Any]`，字段与现有 `tasks.py` 一致
- [ ] 测试：
  - 刚创建的记录：snapshot 只有 `task_id / status / prompt / created_at`，没有 `started_at` / `result` / `error`
  - 设置 `started_at`、`finished_at` 后有 `duration_seconds`，且等于 `round(finished-started, 2)`
  - `result={}` 时 snapshot 里**有** `result` 且为 `{}`
  - `error="boom"` 时有 `error`
  - `created_at` 输出是字符串（不是 float）

**学习点**：为什么内部时间和对外时间格式要分开；条件字典构造；`round()`。

**常见坑**
- 现有代码用 `if self.started_at:` / `if self.finished_at:` / `if self.error:`，保持和现有 `tasks.py` 一致即可（本题不讨论时间戳为 `0` 的极端情况）。
- 不要把 `result` 写成 `if self.result:`，否则空字典会被漏掉。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): add snapshot and iso formatting`

---

## Issue 11 — `TaskManager.__init__`、`submit` v1、`get`、`list`

**目标**：先实现一个**同步版**的任务容器：提交时只创建记录，不启动后台协程。

**要写的代码**
- `class TaskManager`
- `__init__(self, max_keep: int = 100)`：`self._tasks: dict[str, TaskRecord] = {}`、`self._max_keep = max_keep`
- `submit(self, prompt, runner)` v1：
  - 生成 `task_id = uuid.uuid4().hex[:12]`（32 位十六进制取前 12 位）
  - 创建 `TaskRecord`
  - 放进 `self._tasks`
  - 返回 record
  - 注意：`runner` 参数先收下但这一步还不用它
- `get(self, task_id) -> TaskRecord | None`：`self._tasks.get(task_id)`
- `list(self, limit=20) -> list[TaskRecord]`：
  - 按 `created_at` 倒序
  - 取前 `max(1, limit)` 条
  - 提示：`sorted(self._tasks.values(), key=lambda r: r.created_at, reverse=True)[: max(1, limit)]`

**测试**
- `submit("hello", fake_runner)` 返回的记录 `status == "queued"`、`len(task_id) == 12`
- 连续 submit 两次，`task_id` 不同
- `get(id)` 返回同一个 record；`get("nope")` 返回 `None`
- `list()` 排序：把三条记录的 `created_at` 分别改成 `100.0 / 300.0 / 200.0` 后，返回顺序是 `300, 200, 100`
- `list(limit=2)` 只返回 2 条；`list(limit=0)` 不报错且返回 1 条
- 测试全部用 `asyncio.run` 包起来也可以，但这一节的方法都是同步的，直接调用就行

**学习点**：`uuid.uuid4().hex`、`dict` 当内存存储、`sorted(..., key=..., reverse=True)`、`lambda` 匿名函数、字典的 `.get` 与下标 `[]` 的区别。

**常见坑**
- `created_at` 在测试里用真实时间可能几乎一样，所以排序测试直接改记录的 `created_at` 字段，别依赖 `sleep`。
- `list` 不要原地改 `self._tasks` 的顺序。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): add TaskManager container, get and list`

---

## Issue 12 — `submit` v2 与 `_run` 正常路径（`queued → running → completed`）

**目标**：让任务真正在后台跑起来。

**这一节讲什么**

- `submit()` 里用 `asyncio.create_task(self._run(record, runner))` 启动后台协程，把返回的 `Task` 存到 `record.handle`
- `_run` 的骨架：

```python
async def _run(self, record, runner):
    record.status = "running"
    record.started_at = time.time()
    try:
        record.result = await runner()
        record.status = "completed"
    finally:
        record.finished_at = time.time()
```

先只处理成功路径；异常和取消下一题再加。

**步骤**
- [ ] 在 `submit()` 里 `record.handle = asyncio.create_task(self._run(record, runner), name=f"browser-agent-{record.task_id}")`
- [ ] 写 `_run` 的正常路径（先不写 except）
- [ ] 测试：
  - `fake_runner` 里 `await asyncio.sleep(0.02)` 后返回 `{"ok": True}`
  - submit 后立刻断言 `record.status == "queued"`（因为还没 yield 给事件循环）
  - `await asyncio.sleep(0)` 后断言 `record.status == "running"` 且 `started_at` 有值
  - `await record.handle` 后断言 `status == "completed"`、`result == {"ok": True}`、`finished_at` 有值
  - 用 `asyncio.run` 包住异步测试

**学习点**：`create_task` 不立即执行；`await record.handle` 等待任务结束；`name=` 参数便于调试；为什么任务结束后 `finally` 会设 `finished_at`。

**常见坑**
- 如果 `runner` 里没有 `await`（立即返回），`await asyncio.sleep(0)` 后可能直接变成 `completed`，测试要选带 `sleep` 的 runner 才能观察到 `running`。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): run task in background and handle success`

---

## Issue 13 — `_run` 失败路径与部分结果

**目标**：runner 抛异常时，记录 `failed`，保存异常信息；如果异常对象带 `.result` 字典，也保留它。

**要改的代码**

把 `_run` 改成：

```python
try:
    ...
except Exception as exc:
    record.status = "failed"
    record.error = f"{type(exc).__name__}: {exc}"
    partial = getattr(exc, "result", None)
    if isinstance(partial, dict):
        record.result = partial
finally:
    record.finished_at = time.time()
```

注意顺序：`except Exception` 在 `CancelledError` 之前？下一题还会加 `CancelledError` 分支，现在先只加 `Exception`。

**步骤**
- [ ] 写失败分支
- [ ] 测试：
  - runner 抛 `RuntimeError("boom")` → `status == "failed"`、`error == "RuntimeError: boom"`、`result is None`、`finished_at` 有值
  - 自定义异常 `class MyError(Exception): result = {"partial": 1}`，raise 它 → `status == "failed"` 且 `record.result == {"partial": 1}`
  - 不带 `.result` 的异常不会把 `record.result` 设成奇怪的值
- [ ] 记得用 `await record.handle` 等任务结束，再断言（注意：`await record.handle` 遇到异常会重新抛出，先 `try/except` 吞掉或 `await asyncio.gather(record.handle, return_exceptions=True)`）

**学习点**：`type(exc).__name__`、`getattr(obj, "attr", default)`、`isinstance(x, dict)`；异常对象上的自定义属性。

**常见坑**
- `await task` 在任务失败时会抛异常；测试里要处理，否则测试本身会失败。
- 不要在 `except` 里 `raise`，否则后台 Task 会带着异常结束，但记录状态已经写好了；现有代码选择吞掉异常并记录到 `record.error`。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): handle runner exceptions`

---

## Issue 14 — `_run` 取消路径

**目标**：任务被取消时，记录 `cancelled`，并且不吞掉取消。

**这一节讲什么**

`asyncio.CancelledError` 继承自 `BaseException`，`except Exception` 抓不到，必须单独写：

```python
except asyncio.CancelledError:
    record.status = "cancelled"
    raise
```

`raise` 不能省略：告诉调用方「这个任务确实是被取消的」，这样 `task.cancelled()` 才会是 `True`。`finally` 仍会执行，所以 `finished_at` 会被设置。

**步骤**
- [ ] 在 `try` 里 `except Exception` 之前加 `except asyncio.CancelledError` 分支
- [ ] 测试：
  - runner 里 `await asyncio.Event().wait()` 卡住（也可以 `await asyncio.sleep(10)`）
  - submit 后 `await asyncio.sleep(0)` 让它进入 `running`
  - `record.handle.cancel()`
  - 用 `try: await record.handle except asyncio.CancelledError: pass` 等待取消完成
  - 断言 `record.status == "cancelled"`、`finished_at` 有值
  - 再测一种：submit 后立刻 `record.handle.cancel()`（还没开始跑），`await` 后状态最终也要能变成 `cancelled`（这一步如果没有 `_run` 执行，`status` 可能还是 `queued`，先只观察，Issue 16 的 `cancel()` 会处理这种情况）

**学习点**：`CancelledError` 的位置、`BaseException` 与 `Exception` 的区别、`raise` 的意义、`finally` 在取消时仍会执行。

**验收**：`scripts/test.sh -q` 通过；你能解释为什么不能只写 `except Exception`。

**Commit**：`feat(tasks-lab): handle task cancellation in runner`

---

## Issue 15 — `wait()`：等待结束、超时返回、不误杀任务

**目标**：实现「最多等 `timeout_seconds` 秒」的查询方法。

**要改的代码**

```python
async def wait(self, task_id, timeout_seconds=0):
    record = self._tasks.get(task_id)
    if record is None or record.handle is None or record.status in TERMINAL_STATES:
        return record
    if timeout_seconds <= 0:
        return record
    with contextlib.suppress(asyncio.TimeoutError):
        await asyncio.wait_for(asyncio.shield(record.handle), timeout=timeout_seconds)
    return record
```

逐行理解：
- 找不到记录 / 没有句柄 / 已经终态 → 直接返回当前记录
- `timeout_seconds <= 0` → 不等，立即返回当前快照
- `wait_for` 返回 `record` 时，`record` 是同一个对象，`_run` 改的就是它，所以状态是最新的
- `shield`：超时只取消外层等待，不取消后台任务
- `suppress(asyncio.TimeoutError)`：超时是正常情况，不向调用方抛异常

**步骤**
- [ ] 在 `tasks_lab.py` 加 `import contextlib`
- [ ] 写 `wait()`
- [ ] 测试：
  - 未知 `task_id` → 返回 `None`
  - 已 `completed` 的任务，`wait(id, 10)` 立刻返回，`status == "completed"`
  - `timeout_seconds=0` 对正在跑的任务立即返回，状态还是 `running`
  - 用 `time.monotonic()` 测 `wait(running_id, 0.05)` 大约 0.05 秒返回、状态仍 `running`（任务没被杀）
  - 之后 `await record.handle` 任务最终完成
  - 等待成功：对 `sleep(0.02)` 的任务 `wait(id, 1)` 返回 `completed`

**学习点**：`contextlib.suppress` 等价于 `try/except/pass`；`asyncio.shield` 的作用；用同一个 `TaskRecord` 对象观察状态变化。

**常见坑**
- 如果没有 `shield`，超时会把任务取消，后面的 `await record.handle` 会抛 `CancelledError`。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): add wait with timeout and shield`

---

## Issue 16 — `cancel()`

**目标**：提供一个对外的取消方法。

**要改的代码**

```python
async def cancel(self, task_id):
    record = self._tasks.get(task_id)
    if record is None or record.status in TERMINAL_STATES:
        return record
    if record.handle is not None:
        record.handle.cancel()
        with contextlib.suppress(BaseException):
            await record.handle
    record.status = "cancelled"
    record.finished_at = record.finished_at or time.time()
    return record
```

逐点理解：
- 找不到记录或已经终态 → 原样返回，不重复取消
- `record.handle.cancel()`：请求取消后台任务
- `await record.handle`：等它真正结束；因为被取消会抛 `CancelledError`，用 `suppress(BaseException)` 吞掉（注意这里用 `BaseException`，因为 `CancelledError` 不是 `Exception`）
- 取消「还没开始执行」的任务时，`_run` 可能根本没运行，所以这里手动把 `status` 补成 `cancelled`
- `record.finished_at or time.time()`：如果 `_run` 已经填过就不覆盖

**步骤**
- [ ] 写 `cancel()`
- [ ] 测试：
  - 运行中的任务（Event 卡住）：`cancel()` 后 `status == "cancelled"`、`finished_at` 有值
  - 刚 submit 立刻 `cancel()`（不 `sleep`）：最终也是 `cancelled`
  - 已 `completed` 的任务再 `cancel()`：状态保持 `completed`
  - 未知 `task_id`：返回 `None`
  - 调用 `cancel()` 不会抛 `CancelledError` 到测试里

**学习点**：为什么 `await task` 取消后要捕获 `CancelledError`；`suppress` 和普通 `except` 的取舍；`a or b` 的短路写法。

**常见坑**
- 不要在 `cancel()` 里把 `record.handle.cancel()` 当成「立刻结束」；取消需要让出事件循环（`await`）才会完成。
- 不要用 `suppress(Exception)`，抓不到 `CancelledError`。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): add cancel method`

---

## Issue 17 — `_prune()`：控制内存里保留的记录数

**目标**：提交新任务时，如果记录数超过 `max_keep`，只删除最旧的**已结束**任务。

**要改的代码**
- 在 `submit()` 里，把记录放进 `_tasks` 后调用 `self._prune()`（放在 `create_task` 之前）
- 写 `_prune()`：

```python
def _prune(self):
    if len(self._tasks) <= self._max_keep:
        return
    finished = [r for r in self._tasks.values() if r.status in TERMINAL_STATES]
    finished.sort(key=lambda r: r.created_at)
    for record in finished[: len(self._tasks) - self._max_keep]:
        self._tasks.pop(record.task_id, None)
```

逐点理解：
- 记录总数没超过上限 → 什么都不做
- 只从「已结束」记录里挑，正在跑的任务永远不会被删
- 按 `created_at` 从小到大排序（最旧在前）
- 要删 `len(self._tasks) - self._max_keep` 条（注意：这里算的是总数减上限，因为目标是把总数降到 `max_keep` 以内）；如果已结束的记录不够删，切片会自动少于需要删的数量，不会报错
- `pop(task_id, None)`：不存在也不报错

**步骤**
- [ ] 改写 `submit`，加上 `self._prune()`（同时保留 Issue 12 的 `create_task`）
- [ ] 写 `_prune()`
- [ ] 测试：
  - `manager = TaskManager(max_keep=2)`
  - 顺序 submit 并 `await wait(id, 1)` 完成 4 个立即返回的任务
  - 最后 `len(manager._tasks) <= 2`
  - 内存里留下的是最后提交的 2 条（检查 `task_id`）
  - 留一个任务卡在 `Event` 里（`running`），再完成几个其他任务，断言这个 running 任务仍在 `manager._tasks` 里

**学习点**：列表推导式筛选、`sort(key=...)`、切片、`dict.pop(key, default)`、为什么不能无脑删最旧记录（可能有人在等结果）。

**常见坑**
- 不要用 `for i in range(n): self._tasks.pop(finished[i].task_id)` 越界（当已结束记录不足时）；切片更安全。
- `len(self._tasks)` 包含活跃任务，计算要删多少条时要意识到这一点。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(tasks-lab): limit memory with prune`

---

## Issue 18 — 全文对照与下一步

**目标**：把你写的 `tasks_lab.py` 和现有 `tasks.py` 并排对照，确认每一行都能解释。

**步骤**
- [ ] 打开两个文件，逐块对照：
  - import、模块 docstring
  - `TaskRecord` 字段与 `snapshot`
  - `submit`、`_run` 的成功/失败/取消分支
  - `get`、`list`、`wait`、`cancel`、`_prune`
- [ ] 写出你发现的任何差异（通常是无关的格式或顺序）；如果发现行为差异，回到对应 Issue 修 `tasks_lab.py`
- [ ] 在 `learn/notes.md` 里写一句「我现在能看懂 tasks.py 的哪几处、还模糊的是哪几处」
- [ ] 可选：如果你想让生产代码也用你亲手写的版本，执行 `cp browser_use_mcp/tasks_lab.py browser_use_mcp/tasks.py` 前先 `git diff` 看清楚，然后重跑全部测试；如果不放心，**保留两个文件**也可以，`tasks_lab.py` 就是你的参考实现
- [ ] 跑一遍完整测试 `scripts/test.sh -q`
- [ ] 回到 `ISSUES.md`，从 Issue 2 继续做持久化改造（你现在应该能看懂 `ISSUES.md` 里所有关于 `TaskManager` 的说法了）

**验收**：你能不看代码画出 `submit → _run → wait → cancel → _prune` 的流程图，并说出 `queued / running / completed / failed / cancelled` 分别在哪些函数里被赋值。

**Commit**：`docs(learn): finish tasks.py walkthrough`

---

## 附录 A：语法与术语速查

| 写法 | 意思 |
|---|---|
| `from __future__ import annotations` | 让类型标注延迟求值，允许在类定义里写尚未解析的类型（如 `asyncio.Task`），也方便前向引用 |
| `@dataclass` | 自动生成 `__init__` / `__repr__` / `__eq__` |
| `field(default_factory=time.time)` | 每个实例单独调用 `time.time()` 生成默认值 |
| `field(default=None, repr=False)` | 默认 `None`，且打印对象时忽略这个字段 |
| `str \| None` | 类型是 `str` 或 `None`（Python 3.10+ 写法） |
| `dict[str, Any]` | 键为字符串、值为任意类型的字典 |
| `Callable[[], Awaitable[dict[str, Any]]]` | 一个不接受参数、调用后返回「可等待的 dict」的函数；也就是你的 runner |
| `frozenset({...})` | 不可变集合，适合做常量表 |
| `uuid.uuid4().hex[:12]` | 生成 32 位十六进制随机串，取前 12 位当任务 ID |
| `f"{type(exc).__name__}: {exc}"` | f-string 拼接，得到如 `RuntimeError: boom` |
| `getattr(obj, "result", None)` | 取属性，没有就返回 `None`，不抛异常 |
| `isinstance(x, dict)` | 判断是否是字典 |
| `with contextlib.suppress(asyncio.TimeoutError):` | 代码块里抛这个异常时不往外抛，等价于 `try/except TimeoutError: pass` |
| `lambda r: r.created_at` | 匿名函数，`sorted(..., key=lambda r: ...)` 的常见写法 |
| `self._tasks.pop(task_id, None)` | 删除键；键不存在返回 `None` 而不报错 |
| `await asyncio.sleep(0)` | 主动让出一次事件循环，让其他已创建的任务有机会运行 |

### 五个状态

| 状态 | 含义 | 谁设置 |
|---|---|---|
| `queued` | 刚提交，还没开始执行 | `TaskRecord` 默认值 |
| `running` | 正在执行 runner | `_run` 开头 |
| `completed` | runner 正常返回 | `_run` 成功分支 |
| `failed` | runner 抛异常 | `_run` `except Exception` |
| `cancelled` | 被取消 | `_run` `except CancelledError` / `cancel()` 补写 |

### asyncio 关键词

| 关键词 | 一句话解释 |
|---|---|
| coroutine（协程） | `async def` 函数调用后返回的对象，需要被 `await` 或交给事件循环 |
| event loop（事件循环） | 负责调度协程的单线程循环；`asyncio.run()` 启动它 |
| `await` | 等一个协程/任务完成；期间让出控制权 |
| `create_task` | 把协程丢给事件循环后台跑，立即返回 `Task` |
| `Task` | 对后台协程的句柄，可以 `cancel()`、`await`、查 `done()` |
| `Event` | 手动开关，用于让协程停住/放行 |
| `wait_for` | 最多等一段时间，超时会取消被等对象 |
| `shield` | 保护里面的任务不被外层取消 |
| `CancelledError` | 任务被取消时收到的异常，继承 `BaseException` 不是 `Exception` |

---

## 附录 B：运行命令

跑测试：

```bash
scripts/test.sh -q
```

只跑练手测试：

```bash
scripts/test.sh tests/test_tasks_lab.py -q
```

跑 `learn/` 实验：

```bash
env -u LD_PRELOAD -u LD_LIBRARY_PATH PYTHONPATH=. .venv/bin/python learn/01_coroutine.py
```

> 为什么要清 `LD_LIBRARY_PATH`：Trae 终端注入的路径里有旧版 `libsqlite3.so`，不清掉时 `import sqlite3` 会报 `undefined symbol: sqlite3_deserialize`。虽然本清单的实验不一定用到 sqlite，但统一命令省得切换。

---

## 附录 C：进度检查表

- [ ] Issue 1 读懂任务管理器在干嘛
- [ ] Issue 2 协程与 `await`
- [ ] Issue 3 `create_task`
- [ ] Issue 4 Task 结果/异常/取消
- [ ] Issue 5 `Event`
- [ ] Issue 6 `wait_for`
- [ ] Issue 7 `shield` 与 `CancelledError`
- [ ] Issue 8 观察现有 `TaskManager`
- [ ] Issue 9 `TaskRecord`
- [ ] Issue 10 `snapshot`
- [ ] Issue 11 容器 + `submit` v1 + `get` / `list`
- [ ] Issue 12 `submit` v2 + `_run` 成功路径
- [ ] Issue 13 `_run` 失败路径
- [ ] Issue 14 `_run` 取消路径
- [ ] Issue 15 `wait`
- [ ] Issue 16 `cancel`
- [ ] Issue 17 `_prune`
- [ ] Issue 18 全文对照，回到 `ISSUES.md` 继续持久化
