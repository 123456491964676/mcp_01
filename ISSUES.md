# 任务持久化改造：从零开始的 Issue 清单

把 `TaskManager` 从「纯内存字典」改为「内存 + SQLite 持久化」。

**最终目标**

1. 服务重启后，`list_tasks` 仍能看到历史任务。
2. 重启时仍处于 `queued` / `running` 的任务，自动标记为 `failed` 并记录原因。
3. 数据层 `TaskStore` 与业务层 `TaskManager` 分离：`TaskStore` 只收发 `dict` 和标量，不认识 `TaskRecord`；`TaskManager` 负责业务状态与序列化。

**工作方式**

每个 Issue 都按同一节奏完成：

1. 先读「要做什么」和「学习点」。
2. 先写测试，让测试失败。
3. 写最小实现让测试通过。
4. 跑全量测试，确认没有回归。
5. `git commit`（一个 Issue 一个 commit，提交信息见每个 Issue 末尾）。

> 当前仓库状态提醒：旧版清单声称 Issue 1 已完成，但 `browser_use_mcp/store.py` 并不存在，只剩一个空的 `data/tasks.db`。本清单从 Issue 1 重新开始。
> 仓库里的 `data/tasks.db` 是空库，可以直接删掉重来（它在 `.gitignore` 里，不会被提交）。

---

## 目录

- [固定约定](#固定约定)
- [数据模型](#数据模型)
- [TaskStore 接口契约](#taskstore-接口契约)
- [Issue 1–20](#issue-1--测试底座与运行命令)
- [依赖关系与里程碑](#依赖关系与里程碑)
- [环境坑](#已知环境坑)

---

## 固定约定

| 项 | 约定 |
|---|---|
| 数据库 | 标准库 `sqlite3`，不引入 ORM、不引入 aiosqlite |
| 连接方式 | 每个操作新建连接，用完即关；`WAL` + `busy_timeout=5000` |
| 写入方式 | `TaskManager` 每次状态变更同步写库（write-through），写完再继续 |
| `result` | 内存里是 `dict` / `None`；DB 里是 JSON 字符串 / `NULL`；不截断 |
| 时间 | DB 和内存都存 `float`（`time.time()`），只有 `snapshot()` 才格式化成 ISO 字符串 |
| 裁剪 | DB 全量保留；`max_keep` 只限制内存里保留多少条已结束任务 |
| DB 路径 | 环境变量 `BROWSER_USE_TASK_DB`；未设置时默认 `data/tasks.db`（运行期读取，不在 import 时读） |
| 测试 | pytest + `tmp_path` 临时库；每个测试互不影响；异步逻辑用 `asyncio.run()`，不装 pytest-asyncio |
| 运行测试 | `scripts/test.sh`（内部清掉 Trae 注入的 `LD_LIBRARY_PATH`） |

---

## 数据模型

```sql
CREATE TABLE IF NOT EXISTS tasks (
  task_id     TEXT PRIMARY KEY,
  prompt      TEXT NOT NULL,
  status      TEXT NOT NULL,   -- queued | running | completed | failed | cancelled
  created_at  REAL NOT NULL,
  started_at  REAL,
  finished_at REAL,
  result      TEXT,            -- JSON 字符串或 NULL
  error       TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);
```

- `PRAGMA journal_mode=WAL`：持久化属性，建库时执行一次即可。
- `PRAGMA busy_timeout=5000`：每个连接都要设。
- `PRAGMA user_version=1`：schema 版本号，给以后升级表结构用。

---

## TaskStore 接口契约

```python
class TaskStore:
    def __init__(self, db_path: str | Path) -> None: ...
    def init_schema(self) -> None: ...                            # 幂等建表
    def create(self, row: dict[str, Any]) -> None: ...            # INSERT
    def get(self, task_id: str) -> dict[str, Any] | None: ...     # SELECT 单行
    def list(self, limit: int = 20) -> list[dict[str, Any]]: ...  # 按 created_at 倒序
    def update(self, task_id: str, **fields: Any) -> int: ...     # 部分更新，返回 rowcount
    def recover(self, reason: str) -> int: ...                    # queued/running -> failed，返回 rowcount
```

约束：

- `TaskStore` 不 `import TaskRecord`，不处理 JSON 编解码，只收发原始行和标量。
- `get` / `list` 返回 `dict`（`None` 保持 `None`，不要变成字符串 `"None"`）。
- 所有 SQL 使用 `?` 参数占位符；只有列名不能参数化，`update` 必须做白名单校验。

---

## Issue 1 — 测试底座与运行命令

**目标**：装上 pytest，建好 `tests/` 和固定测试脚本，先跑通一个空测试。

**要改的文件**
- `pyproject.toml`：加 `[project.optional-dependencies] dev = ["pytest>=8"]`
- `tests/__init__.py`（可空）
- `tests/test_smoke.py`
- `scripts/test.sh`

**步骤**
- [ ] `.venv/bin/pip install "pytest>=8"`
- [ ] 写 `scripts/test.sh`：

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
exec env -u LD_PRELOAD -u LD_LIBRARY_PATH PYTHONPATH=. .venv/bin/python -m pytest "$@"
```

- [ ] `chmod +x scripts/test.sh`
- [ ] 写 `tests/test_smoke.py`，一个 `def test_smoke(): assert True`
- [ ] 运行 `scripts/test.sh -q` 应显示 1 passed
- [ ] 额外确认 `scripts/test.sh -q` 不会报 `undefined symbol: sqlite3_deserialize`

**学习点**：pytest 怎么发现测试、`tmp_path` 是什么、为什么测试要用临时目录、为什么要清 `LD_LIBRARY_PATH`。

**验收**：`scripts/test.sh -q` 通过；`git status` 里能看到 `scripts/test.sh` 和 `tests/`。

**Commit**：`test: add pytest setup and test runner script`

---

## Issue 2 — `TaskStore` 骨架与连接管理

**目标**：新建 `browser_use_mcp/store.py`，只实现构造和连接上下文，**不建表**、不接入 `TaskManager`。

**要改的文件**
- `browser_use_mcp/store.py`
- `tests/conftest.py`（新增 `store` fixture）
- `tests/test_store.py`

**步骤**
- [ ] `TaskStore.__init__(self, db_path: str | Path)`：保存 `Path(db_path)`，必要时 `parent.mkdir(parents=True, exist_ok=True)`（父目录可能是空字符串 `.`，注意处理）
- [ ] `_connect(self)` 写成 `@contextmanager`：
  - `sqlite3.connect(self.db_path)`
  - `conn.row_factory = sqlite3.Row`
  - 执行 `PRAGMA busy_timeout=5000`
  - 用 `with conn:` 包住 `yield conn`，保证异常回滚、正常提交
  - `finally: conn.close()`
- [ ] `tests/conftest.py`：

```python
@pytest.fixture
def store(tmp_path):
    s = TaskStore(tmp_path / "tasks.db")
    s.init_schema()   # Issue 3 前先临时注释或让 init_schema 为空实现
    return s
```

> Issue 2 阶段可以先不写 `store` fixture，Issue 3 再补。

- [ ] 测试连接：用 `store._connect()` 执行 `SELECT 1`，断言结果是 `1`；断言目录不存在时会自动创建
- [ ] 测试 `sqlite3.Row`：`SELECT 1 AS x` 后 `row["x"] == 1`

**学习点**
- `sqlite3.Connection` 作为上下文管理器只负责 commit/rollback，**不会自动 close**，所以要在 contextmanager 里手动关。
- 每次新建连接为什么比共享连接安全：FastMCP 会把同步 `list_tasks` 丢进线程池，共享连接会撞 `check_same_thread`。
- `sqlite3.Row` 支持下标和列名访问。

**常见坑**
- 不要用 `os.makedirs("")`；`db_path.parent` 是 `.` 时跳过或直接 `mkdir` 都行。
- 不要在这里执行建表 SQL，留到 Issue 3。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(store): add TaskStore connection helper`

---

## Issue 3 — `init_schema()` 幂等建表

**目标**：能重复调用 `init_schema()` 不报错，并且库里有表、索引、WAL 和版本号。

**要改的文件**
- `browser_use_mcp/store.py`
- `tests/test_store.py`

**步骤**
- [ ] `init_schema()` 中执行 `PRAGMA journal_mode=WAL`（连着执行 `conn.execute("PRAGMA journal_mode=WAL").fetchone()`，确认结果；不要包在事务里）
- [ ] 用 `executescript` 执行 `CREATE TABLE IF NOT EXISTS tasks (...)` 和 `CREATE INDEX IF NOT EXISTS idx_tasks_created ...`
- [ ] 读取 `PRAGMA user_version`；如果当前是 `0`，执行 `PRAGMA user_version = 1`；如果已经是 `1` 则不动
- [ ] 补上 `tests/conftest.py` 的 `store` fixture
- [ ] 写测试：
  - 同一路径 `init_schema()` 调用两次不抛异常
  - 新连接查询 `PRAGMA journal_mode` 返回 `"wal"`
  - 查询 `PRAGMA user_version` 返回 `1`
  - 查询 `sqlite_master` 能找到 `tasks` 和 `idx_tasks_created`
  - 检查 `tasks` 的列名集合符合数据模型

**学习点**：`CREATE TABLE IF NOT EXISTS` 为什么幂等；`executescript` 会隐式提交；`PRAGMA` 不能参数化；`user_version` 是给未来迁移用的。

**常见坑**
- `PRAGMA journal_mode=WAL` 在事务里执行可能失败；先执行它再跑其他 SQL。
- 别把 `user_version` 写成每次无条件 `= 1`，否则以后做 v2 迁移会把它重置回 1。

**验收**
```bash
scripts/test.sh tests/test_store.py -q
```
通过；`data/tasks.db` 若存在不会被测试碰到（测试全用 `tmp_path`）。

**Commit**：`feat(store): create tasks schema idempotently`

---

## Issue 4 — `create()` 与 `get()`

**目标**：能插入一行，再按 `task_id` 取回来；不存在的返回 `None`。

**要改的文件**
- `browser_use_mcp/store.py`
- `tests/test_store.py`

**步骤**
- [ ] `create(row)`：把 `task_id / prompt / status / created_at / started_at / finished_at / result / error` 全部用 `?` 占位写入；`row` 里缺少的可选字段用 `None`
- [ ] `get(task_id)`：`SELECT * FROM tasks WHERE task_id = ?`，`fetchone()` 为空返回 `None`，否则 `dict(row)`
- [ ] 测试：
  - 插入完整行后 `get` 返回的 dict 每个字段都和插入值相等
  - 可选字段不传时，`get` 返回的对应值为 `None`，且 SQL 里 `result IS NULL` 为真，「`result = 'None'`」为假
  - 中文 prompt 写入后原样读出
  - `get("不存在")` 返回 `None`
  - 相同 `task_id` 再插一次会抛 `sqlite3.IntegrityError`（主键约束生效）

**学习点**：参数化查询防注入；`dict(sqlite3.Row)`；数据库的 `NULL` 与 Python `None` 的对应；主键约束。

**常见坑**
- 用 `str(row.get("result"))` 会把 `None` 变成 `"None"`，必须原样传 `None`。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(store): add create and get`

---

## Issue 5 — `list()`

**目标**：按 `created_at` 倒序取最近 N 条。

**要改的文件**
- `browser_use_mcp/store.py`
- `tests/test_store.py`

**步骤**
- [ ] `list(limit=20)`：`SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?`
- [ ] 对 `limit` 做 `max(1, int(limit))` 保护（避免 0 或负数）
- [ ] 测试：
  - 空库返回 `[]`
  - 插入 3 条 `created_at` 分别为 `100.0 / 300.0 / 200.0` 的记录，返回顺序是 `300, 200, 100`
  - `limit=2` 只返回前 2 条
  - `limit=0` 不抛异常（按约定至少返回 1 条或空，测试按实现约定断言；建议 `max(1, limit)` 后返回 1 条）

**学习点**：`ORDER BY ... DESC`；`LIMIT ?` 也可以参数化；用显式时间戳让测试不受真实时钟影响。

**常见坑**
- 不要按 `rowid` 或插入顺序排序，业务要求是按创建时间倒序。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(store): add list query`

---

## Issue 6 — `update()`

**目标**：按字段更新一行，只改传入的列；非法列名被拒绝。

**要改的文件**
- `browser_use_mcp/store.py`
- `tests/test_store.py`

**步骤**
- [ ] 定义允许更新的列白名单：`{"status", "started_at", "finished_at", "result", "error"}`
- [ ] `update(task_id, **fields) -> int`：
  - `fields` 为空：直接返回 `0`（不发 SQL）
  - 有字段不在白名单：抛 `ValueError`
  - 动态拼 `UPDATE tasks SET col1 = ?, col2 = ? WHERE task_id = ?`（列名来自白名单，值走 `?`）
  - 返回 `cursor.rowcount`
- [ ] 测试：
  - 只更新 `status`，其他字段保持不变
  - 一次更新多个字段
  - `task_id` 不存在返回 `0`，不抛异常
  - 传入 `prompt` 或 `foo` 抛 `ValueError`
  - 传入 `result=None` 会把列写成 SQL `NULL`

**学习点**：为什么列名不能用 `?` 参数化、白名单校验的写法；`rowcount` 的含义。

**常见坑**
- 不要用 `if fields:` 判断后直接 `", ".join(f"{k} = ?" ...)` 而不校验 `k`。
- 空字段更新不要拼出非法 SQL `SET  WHERE ...`。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(store): add partial update with column whitelist`

---

## Issue 7 — `recover()`

**目标**：在 store 层提供「把僵尸任务标记失败」的 SQL。

**要改的文件**
- `browser_use_mcp/store.py`
- `tests/test_store.py`

**步骤**
- [ ] `recover(reason) -> int`：
  - `UPDATE tasks SET status='failed', error=?, finished_at=? WHERE status IN ('queued','running')`
  - `finished_at` 用 `time.time()`
  - 返回 `cursor.rowcount`
- [ ] 测试（用 `store.create` 造数据）：
  - 造 `queued`、`running`、`completed`、`cancelled` 各一条
  - 调用后返回 `2`
  - 前两条变成 `failed`、`error` 包含 `reason`、`finished_at` 是 float
  - `completed` / `cancelled` 完全不变
  - 再调用一次返回 `0`（幂等）

**学习点**：一条 SQL 批量修复；`WHERE ... IN (...)`；幂等性。

**常见坑**
- 不要把 `failed` 行也覆盖掉；`WHERE` 只匹配 `queued` / `running`。
- 这里只是在 store 层实现，**还没接到启动流程**，启动接入在 Issue 18。

**验收**：`scripts/test.sh -q` 通过。

**Commit**：`feat(store): add stale task recovery query`

---

## Issue 8 — 给现有内存版 `TaskManager` 补回归测试

**目标**：**不改生产代码**，先用测试锁住现有行为，后面重构和接入 DB 才敢放手改。

**要改的文件**
- `tests/conftest.py`（新增 `manager` fixture）
- `tests/test_tasks_memory.py`

**步骤**
- [ ] `tests/conftest.py` 加：

```python
@pytest.fixture
def manager():
    return TaskManager(max_keep=100)   # Issue 10 会改成注入临时 store
```

- [ ] 所有用例只通过公开方法（`submit / get / list / wait / cancel / snapshot`）断言，**不要直接碰 `record.handle`**，这样 Issue 9 拆掉 `handle` 时测试不用改
- [ ] 写测试（用 `asyncio.run` 包异步场景）：
  - `submit` 返回的记录初始 `status == "queued"`，`task_id` 非空，`prompt` 一致
  - 成功后 `status == "completed"`，`result` 是 runner 返回的 dict
  - runner 抛异常后 `status == "failed"`，`error` 包含异常类型和信息
  - 异常对象带 `.result` 字典时，失败记录仍保留该部分结果
  - `cancel` 后 `status == "cancelled"`；取消一个用 `asyncio.Event` 卡住的 runner 也能取消
  - `get(不存在的 id)` 返回 `None`
  - `list` 按 `created_at` 倒序且遵守 `limit`
  - `wait(timeout_seconds=0)` 立即返回当前状态
  - `wait(timeout_seconds=0.05)` 对一个卡住的任务超时返回，且任务本身还在跑（没被杀掉）
  - `_prune`：`max_keep=2`，按顺序完成 4 个任务后，`len(manager._tasks) <= 2`，且内存里保留的是最近的已结束任务

**学习点**：为什么重构前先写「特征测试」；测试公开行为而不是内部字段；`asyncio.Event` 控制异步时序；`time.monotonic()` 测耗时。

**常见坑**
- 不要用 `time.sleep` 等任务结束；用 `await manager.wait(task_id, 1)` 或 `await asyncio.sleep(0)` 让事件循环推进。
- 异步测试里用 `asyncio.run(scenario())` 即可，不必引入 pytest-asyncio。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`test(tasks): lock in TaskManager in-memory behavior`

---

## Issue 9 — 把 `handle` 拆到 `TaskManager._handles`

**目标**：`TaskRecord` 变成纯可序列化数据类；`asyncio.Task` 只存在于 `TaskManager._handles`，行为完全不变。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_memory.py`

**步骤**
- [ ] 删除 `TaskRecord.handle` 字段
- [ ] `TaskManager.__init__` 增加 `self._handles: dict[str, asyncio.Task] = {}`
- [ ] `submit()`：`task = asyncio.create_task(...)` 后存入 `_handles[task_id]`
- [ ] 给 task 加 `add_done_callback`，结束时把 `task_id` 从 `_handles` 移除（注意用默认参数捕获 `task_id`，避免闭包晚绑定）
- [ ] `wait()`：从 `_handles.get(task_id)` 取句柄；没有句柄或任务终态直接返回记录
- [ ] `cancel()`：从 `_handles.get(task_id)` 取句柄并取消
- [ ] 新增测试：
  - `dataclasses.asdict(record)` 可以正常执行，结果里没有 `handle`
  - 任务完成后（`await manager.wait(id, 1)` 后 `await asyncio.sleep(0)`）`manager._handles` 不含该 `task_id`
  - Issue 8 的所有测试不改断言仍然通过

**学习点**：运行时状态 vs 持久化状态的边界；`add_done_callback`；闭包晚绑定。

**常见坑**
- 任务在 `_run` 开始前就被取消时，`_run` 里的 `finally` 不会执行，所以清理 `_handles` 要靠 done callback，不能只靠 `finally`。
- `wait()` 超时必须继续用 `asyncio.shield`，否则等待超时会顺手把任务取消。

**验收**：`scripts/test.sh -q` 全绿；`grep -n "handle" browser_use_mcp/tasks.py` 只在 `_handles` / 局部变量里出现。

**Commit**：`refactor(tasks): move asyncio handle out of TaskRecord`

---

## Issue 10 — `TaskManager` 注入 `TaskStore`，`server.py` 增加工厂

**目标**：`TaskManager` 不再自己决定用哪个数据库；构造时接收 `TaskStore`。`server.py` 用工厂函数按环境变量创建。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `browser_use_mcp/server.py`
- `tests/conftest.py`
- `tests/test_server.py`（新增）

**步骤**
- [ ] `TaskManager.__init__(self, store: TaskStore, max_keep: int = 100)`，保存 `self._store = store`
- [ ] `tests/conftest.py` 改 fixture：

```python
@pytest.fixture
def store(tmp_path):
    s = TaskStore(tmp_path / "tasks.db")
    s.init_schema()
    return s

@pytest.fixture
def manager(store):
    return TaskManager(store=store, max_keep=100)
```

- [ ] `server.py` 增加：

```python
def build_task_manager(db_path: str | Path | None = None) -> TaskManager:
    path = db_path or os.getenv("BROWSER_USE_TASK_DB") or "data/tasks.db"
    store = TaskStore(path)
    store.init_schema()
    return TaskManager(store=store)

_tasks = build_task_manager()
```

- [ ] 注意：`server.py` 的 `load_dotenv` 已在文件顶部，所以 `.env` 里的 `BROWSER_USE_TASK_DB` 在构造 `_tasks` 前已经加载
- [ ] `tests/test_server.py`：
  - `build_task_manager(tmp_path / "x.db")` 会创建数据库文件、建好表
  - `BROWSER_USE_TASK_DB` 环境变量可通过 `monkeypatch.setenv` 影响 `build_task_manager()`（测完自动恢复）
  - 明确不要在 import 阶段调用 `recover`（那是 Issue 18 的 `main()` 职责）

**学习点**：依赖注入；工厂函数；环境变量在运行期读取；测试为什么传临时库。

**常见坑**
- `TaskManager` 里 `from .store import TaskStore` 只用于类型标注时可配合 `from __future__ import annotations`，避免循环导入。
- 此 Issue **还不写任何数据库**（`submit` 仍只操作内存），只是把依赖接好。

**验收**：`scripts/test.sh -q` 全绿；旧测试通过 fixture 自动换用临时库。

**Commit**：`refactor: inject TaskStore into TaskManager`

---

## Issue 11 — `submit()` 同步写入 `queued`

**目标**：调用 `submit()` 返回时，数据库里已经有这条 `queued` 任务。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`（新增）

**步骤**
- [ ] 抽一个小函数或方法 `_record_to_row(record)`，组装 8 个列：`task_id / prompt / status / created_at / started_at / finished_at / result / error`
- [ ] `submit()` 中顺序调整：
  1. 构造 `TaskRecord`
  2. 调用 `self._store.create(row)`（同步）
  3. 再放进 `self._tasks`、`self._prune()`
  4. 最后 `asyncio.create_task` 并存 `_handles`
- [ ] 测试：
  - `submit()` 返回后**立刻** `store.get(task_id)`（中间没有 `sleep`）能看到 `status == "queued"`、`prompt` 一致、`created_at == record.created_at`、`result is None`
  - `store.create` 抛异常时 `submit()` 抛出异常，且 `manager._tasks` 里没有这个 `task_id`（可 monkeypatch 或传一个会失败的假 store）

**学习点**：为什么必须同步写（异步写会产生「刚提交、立刻查询查不到」的竞态）；先落库再启动协程的失败行为。

**常见坑**
- 不要 `await store.create`，它是同步方法；在 async 函数里直接调用即可（sqlite 写入很短，阻塞事件循环可接受，本改造不引入异步数据库）。
- `submit` 里 `record` 的 `status` 默认就是 `"queued"`，不需要额外改。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`feat(tasks): persist task row on submit`

---

## Issue 12 — `_transition()` 与正常路径写透（running → completed）

**目标**：任务进入 `running` 和 `completed` 时，内存与数据库同步更新；`result` 以 JSON 存储。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`

**步骤**
- [ ] 添加 `json` 导入，编写结果编码约定：`None -> None`，`dict -> json.dumps(dict, ensure_ascii=False)`
- [ ] 新增 `_transition(self, record, status, **fields)`：
  - 先更新内存 `record`：`status` 和每个 `fields` 属性
  - 再构造 DB 字段：`{"status": status}` + 其他字段；其中 `result` 如果非 `None` 要 JSON 编码成字符串
  - 调用 `self._store.update(record.task_id, **db_fields)`
  - 注意 `record.result` 在内存里必须保持 `dict`，只有传给 DB 的副本变成 JSON 字符串（这是最容易写错的地方）
- [ ] 改写 `_run()` 正常路径：
  - 开始时 `_transition(record, "running", started_at=time.time())`
  - runner 成功后 `_transition(record, "completed", result=result, finished_at=time.time())`
  - `finally`：如果 `record.finished_at is None`，补设置 `record.finished_at` 并只 `store.update(task_id, finished_at=...)`，**不覆盖状态**
- [ ] 测试：
  - 用 `asyncio.Event` 卡住 runner：submit 后 `await asyncio.sleep(0)`，DB 中已是 `running` 且 `started_at` 有值；放行后 `await manager.wait(id, 1)`，DB 中 `completed`、`result` 可 `json.loads` 回原 dict、`finished_at` 有值
  - 内存 `record.result` 仍是 dict（不是字符串）
  - `snapshot()` 输出字段与改造前一致（`status / result / duration_seconds`）

**学习点**：write-through 一致性；内存模型（dict）与存储模型（JSON 文本）在边界处转换；`finally` 只兜底时间、不覆盖状态。

**常见坑**
- 如果直接把 JSON 字符串赋给 `record.result`，`snapshot()` 返回给 LLM 的结果就会变成字符串，破坏对外接口。
- `finished_at` 只应在终态设置；不要在 `running` 时设置。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`feat(tasks): write-through running and completed transitions`

---

## Issue 13 — 失败路径写透

**目标**：runner 抛异常时，DB 写入 `failed`、`error`，如果有部分结果也保留。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`

**步骤**
- [ ] `_run()` 的 `except Exception as exc:` 分支改为：
  - 组装 `error = f"{type(exc).__name__}: {exc}"`
  - 取 `partial = getattr(exc, "result", None)`；只有 `isinstance(partial, dict)` 才作为 `result` 更新
  - 调用 `_transition(record, "failed", error=error, finished_at=time.time(), ...)`（有 partial 时带上 `result=partial`）
- [ ] 测试：
  - runner 抛 `RuntimeError("boom")` → DB 中 `status='failed'`、`error` 包含 `RuntimeError: boom`、`result IS NULL`、`finished_at` 有值
  - runner 抛一个带 `.result = {"status": "timeout", "steps": 3}` 的自定义异常（可复用 `AgentRunError` 的思路）→ DB 中 `failed` 且 `json.loads(result) == {...}`
  - 内存 `record.result` 仍是 dict，`snapshot()` 里包含部分结果

**学习点**：异常路径同样要写透；为什么失败也要保留部分结果；`_transition` 复用带来的收益。

**常见坑**
- 不要只在 `finally` 里更新状态；`finally` 不知道任务为什么结束。
- 不要把异常对象本身存进 `error` 列，存可读字符串。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`feat(tasks): persist failed status and partial results`

---

## Issue 14 — 取消路径写透

**目标**：无论任务在运行中被取消，还是刚提交还没开始就被取消，DB 里都可靠地记录 `cancelled`。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`

**步骤**
- [ ] `_run()` 的 `except asyncio.CancelledError:` 分支：
  - 调用 `_transition(record, "cancelled", finished_at=time.time())`
  - 继续 `raise`（不要吞掉取消）
  - 注意 `_transition` 内部是同步 `store.update`，没有 `await`，所以协程被取消时也能安全写完
- [ ] `cancel()` 方法：
  - 取消并等待 handle 后，如果记录还不是终态（例如任务还没开始就被取消），调用 `_transition(record, "cancelled", finished_at=record.finished_at or time.time())`
  - 已经是终态则直接返回，不重复覆盖
- [ ] 测试：
  - 运行中取消：runner 卡在 `asyncio.Event().wait()`；submit 后 `await asyncio.sleep(0)`；`await manager.cancel(id)`；DB 中 `cancelled`、`finished_at` 有值
  - 提交后立刻取消（不 `sleep`）：DB 中仍是 `cancelled`，不能停在 `queued`
  - 对已完成任务调用 `cancel()`，DB 状态仍为 `completed`（不被覆盖）
  - `finally` 不会把 `cancelled` 改回其他状态

**学习点**：协程取消的时序；「任务还没开始就被取消」时 `_run` 根本不会执行的边界情况；为什么用同步 DB 写入避免了取消期间 await 被打断的问题。

**常见坑**
- 原代码在 `cancel()` 里直接改 `record.status` 而不写库；这里必须走 `_transition` 写透。
- 如果以后换成异步数据库驱动，`CancelledError` 分支需要 `asyncio.shield`；当前同步实现不需要，但要知道这个前提。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`feat(tasks): persist cancelled status reliably`

---

## Issue 15 — 行还原成 `TaskRecord`

**目标**：写一个纯函数，把 `store.get` 返回的 dict 还原成 `TaskRecord`，`result` 反序列化成 dict。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`

**步骤**
- [ ] 新增模块级函数 `_row_to_record(row: dict[str, Any]) -> TaskRecord`：
  - 读取 8 个列
  - `result`：`None` 保持 `None`，否则 `json.loads(row["result"])`
  - `handle` 已不存在（Issue 9 已移除）
- [ ] 测试纯函数（不需要真数据库，直接传 dict）：
  - 完整行（含 result JSON 字符串）还原后每个字段正确
  - `result=None` 时还原为 `None`
  - 中文 prompt 和含中文的 result 正常
  - 时间字段保持 float
  - 还原后的 `record.snapshot()` 与预期快照一致（`duration_seconds` 计算正确）

**学习点**：双向映射（record → row 在 Issue 11，row → record 在这里）；JSON 反序列化边界；纯函数最好测。

**常见坑**
- `if row["result"] is not None:` 才能判断；空字符串 `""` 也是合法字符串，不要用 `if row["result"]:` 误判（虽然正常写入不会产生空串）。
- 不要在这里调用数据库或修改内存。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`feat(tasks): add row to TaskRecord mapping`

---

## Issue 16 — `list()` 改读数据库

**目标**：`TaskManager.list()` 从数据库取最近任务，重启后能看到历史记录。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`

**步骤**
- [ ] `TaskManager.list(limit)` 改为：
  - `rows = self._store.list(max(1, limit))`
  - 返回 `[_row_to_record(row) for row in rows]`
- [ ] 测试：
  - 用同一个 `tmp_path` 数据库构造 `manager1`，通过 `store.create` 或 `submit` 写入任务；再构造新的 `TaskStore(path)` + `TaskManager`（模拟重启），`manager2.list()` 能看到旧任务
  - 排序为 `created_at` 倒序、遵守 `limit`
  - 在内存中刚 submit 的任务也能被 `list()` 查到（因为 Issue 11 已同步写库）
  - `list()` 返回的记录 `handle` 无关、可 `snapshot()`

**学习点**：为什么 `list` 可以直接以 DB 为准（write-through 保证已写库）；「重启」在测试里就是「用同一路径新建 store 和 manager」。

**常见坑**
- 不要同时把内存和 DB 结果拼接去重，容易产生重复或排序错乱；DB 是唯一查询来源。
- 注意 `TaskStore.list()` 返回的顺序已经是倒序，不要再按内存对象的旧状态覆盖。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`feat(tasks): read task list from database`

---

## Issue 17 — `get()` 的 DB 兜底与 `wait()` 退化

**目标**：查一条任务时内存优先、DB 兜底；查历史任务时 `wait_seconds > 0` 也立即返回，不会傻等。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`
- `tests/test_server.py`（可选，测 `get_task` 工具层语义）

**步骤**
- [ ] `TaskManager.get(task_id)`：
  - `self._tasks.get(task_id)` 命中就返回
  - 否则 `row = self._store.get(task_id)`；为 `None` 返回 `None`，否则 `_row_to_record(row)`
- [ ] `wait(task_id, timeout_seconds=0)`：
  - `record = self.get(task_id)`（而不是只查 `_tasks`）
  - 如果 `record is None` 返回 `None`
  - 取 `handle = self._handles.get(task_id)`；如果 `handle is None` 或 `record.status in TERMINAL_STATES`，立即返回 `record`
  - 否则维持原有 `timeout<=0` 和 `asyncio.wait_for(asyncio.shield(handle), ...)` 逻辑
- [ ] 测试：
  - 重启模拟：`manager2.get(旧 task_id)` 返回记录而不是 `None`；字段正确
  - 历史任务 `await manager2.wait(旧 id, timeout_seconds=60)` 在 0.5 秒内返回（用 `time.monotonic()` 测）
  - 未知 id：`get` 返回 `None`，`wait` 返回 `None`
  - 活跃任务 `wait(timeout)` 超时仍不会取消任务（回归 Issue 8 的用例）
  - 服务层：`get_task` 对旧任务返回快照而不是 `{"status": "not_found"}`

**学习点**：「可查询的历史」与「可等待的运行时任务」的语义区别；`wait` 优雅退化；内存优先避免 DB 不必要查询。

**常见坑**
- 从 DB 还原的记录没有 `_handles` 条目是正常的，不能因此报错。
- 别把 DB 查出来的历史记录塞回 `self._tasks` 假装活跃任务，避免污染裁剪逻辑。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`feat(tasks): fall back to database for get and wait`

---

## Issue 18 — 启动恢复接入 `server.main()`

**目标**：服务启动时，把上次残留的 `queued/running` 任务标记为 `failed`，并记录日志。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `browser_use_mcp/server.py`
- `tests/test_tasks_persistence.py`

**步骤**
- [ ] `tasks.py` 加模块 logger：`logger = logging.getLogger(__name__)`
- [ ] `TaskManager` 增加方法：

```python
def recover_on_startup(self, reason: str = "服务重启，任务中断") -> int:
    count = self._store.recover(reason)
    if count:
        logger.info("恢复了 %d 条中断任务", count)
    return count
```

- [ ] `server.py` 的 `main()` 中，在 `mcp.run(...)` 之前调用 `_tasks.recover_on_startup()`
- [ ] 不要把 `recover_on_startup()` 放到模块顶层（import 时执行），否则测试一 import server 就会改数据库
- [ ] 测试：
  - 用临时 store 造 `queued` / `running` / `completed`，调用 `manager.recover_on_startup("服务重启，任务中断")`，返回 `2`，前两条变 `failed` 且 `error` 含原因，`completed` 不变
  - 再调用一次返回 `0`
  - 用 `caplog` 或简单断言确认日志有记录（可选）

**学习点**：启动恢复的时机与幂等；日志不要用 `print`；为什么 import 期副作用会害测试。

**常见坑**
- 不要只写一条 `if count > 0: logger.info(...)` 却把恢复放在工具函数首次调用时，那样不符合「启动时恢复」。

**验收**：`scripts/test.sh -q` 全绿；本地跑一下 `main` 前可手动造一条 `running` 验证。

**Commit**：`feat: recover stale tasks on server startup`

---

## Issue 19 — 裁剪策略：只裁内存，不删数据库

**目标**：`max_keep` 只是内存缓存上限；数据库永远保留全部历史。

**要改的文件**
- `browser_use_mcp/tasks.py`
- `tests/test_tasks_persistence.py`

**步骤**
- [ ] 检查 `_prune()`：
  - 只从 `self._tasks` 移除已结束且最旧的记录
  - 不删 `self._handles` 中仍在跑的任务
  - 不从数据库 `DELETE`
  - 活跃任务（`queued/running`）不能因裁剪丢失
- [ ] 确认 `max_keep` 语义：内存中最多保留 `max_keep` 条记录（活跃任务 + 最近已结束任务）；超出时从最旧的已结束任务开始移除
- [ ] 测试：
  - `max_keep=3`，顺序提交并等待完成 8 个任务（用假 runner）
  - `len(manager._tasks) <= 3`
  - `manager.list(limit=100)` 仍返回 8 条（从 DB 来，包括被裁出内存的）
  - 最早那条的 `task_id` 仍能通过 `get` 从 DB 查到
  - 所有任务完成后 `manager._handles` 为空
  - 存活的 `running` 任务不会因为裁剪被移出内存（可用 Event 卡住一个任务，再完成若干其他任务验证）

**学习点**：缓存与存储的职责边界；为什么持久化后不能沿用「内存丢 = 数据丢」的假设。

**常见坑**
- 裁剪后如果 `get` 只查内存会找不到旧任务，但 Issue 17 已改成 DB 兜底。
- 不要用 `len(self._tasks) - max_keep` 去切 `finished` 列表时把活跃任务算进去，现有实现要小心遍历顺序。

**验收**：`scripts/test.sh -q` 全绿。

**Commit**：`fix(tasks): limit prune to in-memory cache only`

---

## Issue 20 — 收尾：启动脚本、文档与端到端验收

**目标**：把「怎么跑、怎么验收」固定下来，做一次完整的手工端到端检查。

**要改的文件**
- `scripts/run.sh`
- `.env.example`（确认已有 `BROWSER_USE_TASK_DB` 说明）
- `README.md` 或本文件顶部（可选）
- `tests/test_tasks_persistence.py`（补一个完整流程测试，可选但推荐）

**步骤**
- [ ] 写 `scripts/run.sh`：

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
exec env -u LD_PRELOAD -u LD_LIBRARY_PATH PYTHONPATH=. \
  .venv/bin/python -m browser_use_mcp.server "$@"
```

- [ ] `chmod +x scripts/run.sh`
- [ ] 写一个端到端测试（假 runner，不依赖真实浏览器/LLM）：
  - 用临时库创建 `manager1`，提交一个成功任务和一个失败任务并等待结束
  - 关闭/丢弃 `manager1`，用同一路径创建 `manager2`
  - 断言 `manager2.list()` 能看到两条历史
  - 手动写入一条 `running` 记录（用 `store.create` 或 `update`），调用 `manager2.recover_on_startup()`，断言变 `failed`
- [ ] 手工冒烟服务启动（不需要真正跑 Agent）：

```bash
BROWSER_USE_TASK_DB=/tmp/browser-use-mcp-smoke.db scripts/run.sh --transport http --port 8765
```

  确认服务能启动、无 sqlite 导入错误，然后 Ctrl-C 关掉；检查 `/tmp/browser-use-mcp-smoke.db` 存在且有 `tasks` 表。

**学习点**：把环境相关的启动命令固化；端到端测试怎么写而不依赖外部 LLM。

**验收**：`scripts/test.sh -q` 全绿；`git status` 干净后按 Issue 逐个提交。

**Commit**：`chore: add run script and end-to-end persistence verification`

---

## 依赖关系与里程碑

```
Issue 1 → 2 → 3 → 4 → 5 → 6 → 7
                              │
Issue 8 → 9 ──────────────────┤
                              ▼
                          Issue 10 → 11 → 12 → 13 → 14
                                                     │
                                          15 → 16 → 17
                                                     │
                                          Issue 18 ──┤
                                                     ▼
                                                 Issue 19 → 20
```

说明：
- Issue 2–7 是纯 `TaskStore`，可以独立测试，不碰 `TaskManager`。
- Issue 8–9 是纯内存重构，随时可回滚，不影响已有功能。
- Issue 10 之后才真正把两层接起来。
- Issue 15 的纯函数既被 16/17 使用，也可以单独先写先测。
- Issue 18（启动恢复）和 Issue 19（裁剪）互不依赖，可以先做 19 再做 18，但都依赖 17。

**三个里程碑**
1. **存储层可用**：Issue 1–7 完成，`TaskStore` 的增删改查和 recover 全部有测试。
2. **写入写透**：Issue 10–14 完成，任务状态怎么变，DB 就怎么变。
3. **重启可见**：Issue 15–19 完成，重启后 `list_tasks` 能看到历史，僵尸任务变 `failed`。

---

## 已知环境坑

1. **Trae 终端注入 `LD_LIBRARY_PATH` 会破坏 `import sqlite3`**

   报错：`undefined symbol: sqlite3_deserialize`。原因是 Trae 注入的库路径里旧版 `libsqlite3.so.0` 顶掉了系统库。所有运行都要用：
   ```bash
   env -u LD_PRELOAD -u LD_LIBRARY_PATH PYTHONPATH=. .venv/bin/python ...
   ```
   本清单的 `scripts/test.sh` / `scripts/run.sh` 已固化。

2. **`.env` 里的 `BROWSER_USE_TASK_DB` 写绝对路径**

   MCP 客户端启动时的 cwd 未必是项目目录，相对路径 `data/tasks.db` 会漂移。仓库 `.env.example` 已有说明。

3. **时间字段保持 `float`**

   DB 和 `TaskRecord` 都用 `time.time()` 的浮点数。不要存字符串，否则排序、`wait()`、`duration_seconds` 都会坏。`_iso()` 只在 `snapshot()` 对外展示时使用。

4. **`result` 可能很大**

   `final_result` 是长文本，`downloads` 是路径列表。DB 不截断，但 `list_tasks` / `get_task` 返回给 LLM 前，如果以后发现太大，应在 `snapshot()` 层裁剪，不要改 `TaskStore`。

5. **同步 sqlite 会短暂阻塞事件循环**

   每次写库是毫秒级，当前规模可以接受；不要因此上 aiosqlite 或 `asyncio.Lock`。以后如果量大了，再把 `store` 调用包进 `asyncio.to_thread`，那是后续独立 Issue。

6. **不要在 import 时做数据库副作用**

   `server.py` 顶层 `_tasks = build_task_manager()` 会建表（幂等，可接受），但 `recover_on_startup()` 必须在 `main()` 里调用，否则测试 import server 就会改库。
