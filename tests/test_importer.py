from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import openpyxl
import pytest

from core.db_importer import SandboxManager
from core.schema_inspector import inspect_database
from core.sql_executor import execute_sql


def test_import_valid_sqlite_and_reset_sandbox(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    src = tmp_path / "sample.db"
    conn = sqlite3.connect(str(src))
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    conn.executemany("INSERT INTO items(name) VALUES (?)", [("alpha",), ("beta",)])
    conn.commit()
    conn.close()

    meta = mgr.import_file(src.read_bytes(), "sample.db")
    db_path, _ = mgr.get_session(meta["session_id"])

    res = execute_sql(db_path, "DELETE FROM items WHERE name = 'alpha';")
    assert res["ok"] is True
    assert execute_sql(db_path, "SELECT COUNT(*) AS c FROM items;")["rows"][0][0] == 1

    mgr.reset_sandbox(meta["session_id"])
    assert execute_sql(db_path, "SELECT COUNT(*) AS c FROM items;")["rows"][0][0] == 2


def test_reject_invalid_sqlite_and_unsupported_ext(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    with pytest.raises(ValueError):
        mgr.import_file(b"not a real sqlite database file", "fake.db")
    with pytest.raises(ValueError):
        mgr.import_file(b"hello", "notes.txt")


def test_import_mysql_dialect_sql_script(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    mysql_sql = """
    /*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
    LOCK TABLES `accounts` WRITE;
    CREATE TABLE `accounts` (
      `id` INT(11) UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'primary id',
      `username` VARCHAR(64) NOT NULL,
      `status` ENUM('active','disabled') NOT NULL DEFAULT 'active',
      `updated_at` DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      PRIMARY KEY (`id`),
      UNIQUE KEY `uk_username` (`username`),
      KEY `idx_status` (`status`)
    ) ENGINE=InnoDB AUTO_INCREMENT=3 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    INSERT INTO `accounts` (`username`, `status`) VALUES ('alice', 'active'), ('bob', 'disabled');
    UNLOCK TABLES;
    """
    meta = mgr.import_file(mysql_sql.encode("utf-8"), "mysql_dump.sql")
    db_path, _ = mgr.get_session(meta["session_id"])
    schema = inspect_database(db_path)
    assert schema["summary"]["table_count"] == 1
    assert schema["tables"][0]["row_count"] == 2
    assert any("MySQL" in n for n in meta["notes"])


def test_import_postgresql_dialect_sql_script(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    pg_sql = """
    CREATE TABLE public.tickets (
        id BIGSERIAL PRIMARY KEY,
        title TEXT NOT NULL,
        payload JSONB,
        created_at TIMESTAMP DEFAULT NOW()
    );
    INSERT INTO public.tickets (title, payload) VALUES ('bug-1'::text, '{}'::jsonb);
    """
    meta = mgr.import_file(pg_sql.encode("utf-8"), "pg_dump.sql")
    db_path, _ = mgr.get_session(meta["session_id"])
    res = execute_sql(db_path, "SELECT title FROM tickets;")
    assert res["ok"] is True
    assert res["rows"][0][0] == "bug-1"


def test_import_csv_with_type_inference(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    csv_bytes = "id,name,price\n1,Keyboard,299.5\n2,Mouse,129.0\n".encode("utf-8-sig")
    meta = mgr.import_file(csv_bytes, "products_list.csv")
    db_path, _ = mgr.get_session(meta["session_id"])
    schema = inspect_database(db_path)
    cols = {c["name"]: c["type"] for c in schema["tables"][0]["columns"]}
    assert cols["id"] == "INTEGER"
    assert cols["price"] == "REAL"
    assert cols["name"] == "TEXT"


def test_import_multisheet_xlsx(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "customers"
    ws1.append(["id", "email"])
    ws1.append([1, "a@example.com"])
    ws2 = wb.create_sheet("orders")
    ws2.append(["order_id", "customer_id", "amount"])
    ws2.append([10, 1, 88.5])
    buf = io.BytesIO()
    wb.save(buf)

    mgr = SandboxManager(tmp_path / "data")
    meta = mgr.import_file(buf.getvalue(), "biz.xlsx")
    db_path, _ = mgr.get_session(meta["session_id"])
    schema = inspect_database(db_path)
    assert schema["summary"]["table_count"] == 2
    assert any(e["from_table"] == "orders" and e["to_table"] == "customers" for e in schema["er_graph"]["edges"])
