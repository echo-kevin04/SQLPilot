from __future__ import annotations

from pathlib import Path

from core.db_importer import SandboxManager
from core.schema_inspector import inspect_database
from core.sql_executor import check_sql_safety, execute_sql, export_rows_csv, export_rows_xlsx, run_qa_audit


def test_safety_guardrails_block_destructive_sql(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    meta = mgr.load_demo("ecommerce_orders")
    db_path, _ = mgr.get_session(meta["session_id"])

    for dangerous in [
        "DELETE FROM users;",
        "UPDATE users SET status = 'frozen'",
        "DROP TABLE orders;",
        "ATTACH DATABASE '/tmp/other.db' AS other;",
    ]:
        res = execute_sql(db_path, dangerous, allow_dangerous=False)
        assert res["ok"] is False
        assert res["blocked"] is True

    # Safe DELETE with WHERE passes
    safe = execute_sql(db_path, "DELETE FROM users WHERE id = 999999;", allow_dangerous=False)
    assert safe["ok"] is True
    assert safe["blocked"] is False

    # Comments containing WHERE must not bypass guardrail
    bypass = check_sql_safety("DELETE FROM users -- WHERE id = 1")
    assert bypass["blocked"] is True


def test_explain_query_plan_detects_scan_and_index(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    meta = mgr.load_demo("ecommerce_orders")
    db_path, _ = mgr.get_session(meta["session_id"])

    idx_res = execute_sql(db_path, "SELECT * FROM orders WHERE user_id = 5;")
    assert idx_res["ok"] is True
    assert any("USING INDEX" in p.upper() for p in idx_res["query_plan"])

    scan_res = execute_sql(db_path, "SELECT * FROM users WHERE username = 'buyer_01';")
    assert scan_res["ok"] is True
    assert any("SCAN" in p.upper() for p in scan_res["query_plan"])
    assert any("全表扫描" in h for h in scan_res["hints"])


def test_qa_audit_detects_planted_dirty_data(tmp_path: Path) -> None:
    mgr = SandboxManager(tmp_path / "data")
    meta = mgr.load_demo("ecommerce_orders")
    db_path, _ = mgr.get_session(meta["session_id"])
    schema = inspect_database(db_path)

    audit = run_qa_audit(db_path, schema)
    assert audit["errors"] == 0
    assert audit["failed"] >= 5

    failed_kinds = {f["check_kind"] for f in audit["findings"] if f["status"] == "FAIL"}
    assert "orphan_fk" in failed_kinds
    assert "duplicate_key" in failed_kinds
    assert "null_blank" in failed_kinds
    assert "negative_boundary" in failed_kinds


def test_export_csv_and_xlsx(tmp_path: Path) -> None:
    cols = ["id", "name", "amount"]
    rows = [[1, "测试订单", 128.5], [2, None, 0.0]]
    csv_bytes = export_rows_csv(cols, rows)
    assert "测试订单".encode("utf-8") in csv_bytes
    xlsx_bytes = export_rows_xlsx(cols, rows, sheet_name="Audit")
    assert xlsx_bytes[:2] == b"PK"
    assert len(xlsx_bytes) > 1000
