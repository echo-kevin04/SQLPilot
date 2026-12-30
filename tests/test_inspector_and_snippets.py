from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core.db_importer import SandboxManager
from core.schema_inspector import inspect_database
from core.snippet_generator import generate_snippets


@pytest.mark.parametrize("demo_key", ["ecommerce_orders", "enterprise_rbac"])
def test_demo_schema_inspection_and_all_read_snippets_execute(tmp_path: Path, demo_key: str) -> None:
    mgr = SandboxManager(tmp_path / "data")
    meta = mgr.load_demo(demo_key)
    db_path, _ = mgr.get_session(meta["session_id"])

    schema = inspect_database(db_path)
    assert schema["summary"]["table_count"] == 5
    assert schema["summary"]["relation_count"] >= 4
    assert schema["summary"]["total_rows"] >= 150

    snippets = generate_snippets(schema)
    cats = {s["category"] for s in snippets}
    assert {"basic", "join", "analytics", "qa_audit", "dml_ddl"}.issubset(cats)

    conn = sqlite3.connect(str(db_path))
    try:
        for s in snippets:
            if s["category"] in ("basic", "join", "analytics", "qa_audit"):
                cur = conn.execute(s["sql"])
                _ = cur.fetchall()
    finally:
        conn.close()


def test_inferred_fk_and_semantic_tags(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    sql = """
    CREATE TABLE members (
        id INTEGER PRIMARY KEY,
        email TEXT,
        phone TEXT
    );
    CREATE TABLE invoices (
        id INTEGER PRIMARY KEY,
        member_id INTEGER,
        total_amount REAL,
        status TEXT,
        created_at TEXT
    );
    INSERT INTO members VALUES (1, 'x@example.com', '13800001111');
    INSERT INTO invoices VALUES (1, 1, 199.0, 'paid', '2026-12-01');
    """
    meta = mgr.import_file(sql.encode("utf-8"), "implicit_fk.sql")
    db_path, _ = mgr.get_session(meta["session_id"])
    schema = inspect_database(db_path)

    edges = schema["er_graph"]["edges"]
    assert len(edges) == 1
    assert edges[0]["from_table"] == "invoices"
    assert edges[0]["to_table"] == "members"
    assert edges[0]["declared"] is False

    inv_cols = {c["name"]: c["tags"] for c in schema["tables"][0]["columns"]}
    assert "foreign_key" in inv_cols["member_id"]
    assert "money_amount" in inv_cols["total_amount"]
    assert "status_enum" in inv_cols["status"]
    assert "timestamp" in inv_cols["created_at"]
    mem_cols = {c["name"]: c["tags"] for c in schema["tables"][1]["columns"]}
    assert "pii_contact" in mem_cols["email"]
    assert "pii_contact" in mem_cols["phone"]
