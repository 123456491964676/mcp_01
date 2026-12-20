from __future__ import annotations
import sqlite3
from browser_use_mcp.store import TaskStore

# 测试数据库连接是否成功
def test_connect_select_1(tmp_path):
    store = TaskStore(tmp_path / "test.db")
    with store._connect() as conn:
        row = conn.execute("select 1").fetchone()
        # assert row == (1,)
        assert row[0] == 1

def test_connection_missing_parent_dirs(tmp_path):
    # 如果该目录已经存在，则断言失败
    db_path = tmp_path / "sub" / "dir" /"tasks.db"
    assert not db_path.exists()

    # 测试目录是否成功生成，如果没有成功生成，则断言失败
    store = TaskStore(db_path)
    
    # 测试数据库连接是否成功
    with store._connect() as conn:
        assert conn.execute("select 1").fetchone()[0] == 1
        assert db_path.exists()

# 测试数据库连接是否成功
def test_row_factory_allows_column_name_access(tmp_path):
    store = TaskStore(tmp_path / "test.db")
    with store._connect() as conn:
        row = conn.execute("select 1 as x").fetchone()
    
    assert isinstance(row,sqlite3.Row)
    assert row["x"] == 1
    assert row[0] == 1