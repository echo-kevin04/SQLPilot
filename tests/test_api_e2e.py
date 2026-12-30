from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import requests

import server as srv


def _start_app_server():
    httpd = srv.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, f"http://127.0.0.1:{port}"


def test_rest_api_full_lifecycle() -> None:
    httpd, base = _start_app_server()
    try:
        r_health = requests.get(f"{base}/api/health", timeout=5)
        assert r_health.status_code == 200
        assert r_health.json()["service"] == "SQLPilot"

        r_load = requests.post(f"{base}/api/demos/load", json={"key": "ecommerce_orders"}, timeout=10)
        assert r_load.status_code == 200
        data = r_load.json()
        sid = data["session"]["session_id"]
        assert data["schema"]["summary"]["table_count"] == 5
        assert len(data["snippets"]) >= 20

        r_audit = requests.post(f"{base}/api/session/{sid}/qa-audit", json={}, timeout=10)
        assert r_audit.status_code == 200
        assert r_audit.json()["audit"]["failed"] >= 5

        r_blocked = requests.post(
            f"{base}/api/session/{sid}/execute",
            json={"sql": "DELETE FROM users"},
            timeout=10,
        )
        assert r_blocked.status_code == 200
        assert r_blocked.json()["blocked"] is True

        r_exec = requests.post(
            f"{base}/api/session/{sid}/execute",
            json={"sql": "SELECT id, username FROM users LIMIT 3"},
            timeout=10,
        )
        exec_data = r_exec.json()
        assert exec_data["ok"] is True
        assert len(exec_data["rows"]) == 3

        r_csv = requests.post(
            f"{base}/api/session/{sid}/export",
            json={"format": "csv", "columns": exec_data["columns"], "rows": exec_data["rows"]},
            timeout=10,
        )
        assert r_csv.status_code == 200
        assert "username" in r_csv.content.decode("utf-8-sig")

        r_xlsx = requests.post(
            f"{base}/api/session/{sid}/export",
            json={"format": "xlsx", "columns": exec_data["columns"], "rows": exec_data["rows"]},
            timeout=10,
        )
        assert r_xlsx.status_code == 200
        assert r_xlsx.content[:2] == b"PK"

        # Upload CSV via /api/import
        b64 = base64.b64encode(b"id,title\n1,demo\n").decode("ascii")
        r_imp = requests.post(
            f"{base}/api/import",
            json={"filename": "upload_test.csv", "content_base64": b64},
            timeout=10,
        )
        assert r_imp.status_code == 200
        assert r_imp.json()["schema"]["summary"]["table_count"] == 1

        # Reset demo sandbox
        r_reset = requests.post(f"{base}/api/session/{sid}/reset", json={}, timeout=10)
        assert r_reset.status_code == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_nl2sql_self_correction_retries_on_sqlite_error(tmp_path: Path) -> None:
    from core.ai_assistant import nl2sql_with_self_correction
    from core.db_importer import SandboxManager
    from core.schema_inspector import inspect_database

    mgr = SandboxManager(tmp_path / "data")
    meta = mgr.load_demo("ecommerce_orders")
    db_path, _ = mgr.get_session(meta["session_id"])
    schema = inspect_database(db_path)

    replies = [
        json.dumps({"sql": "SELECT wrong_col FROM users LIMIT 1;", "explanation": "first try"}),
        json.dumps({"sql": "SELECT username FROM users LIMIT 2;", "explanation": "fixed column name"}),
    ]
    call_idx = {"n": 0}

    def fake_llm(base_url, api_key, model, messages, timeout=45):
        out = replies[call_idx["n"]]
        call_idx["n"] += 1
        return out

    with patch("core.ai_assistant._call_chat_completion", side_effect=fake_llm):
        res = nl2sql_with_self_correction(
            db_path=db_path,
            schema=schema,
            question="查看两个用户名",
            api_key="sk-mock",
            max_retries=2,
        )

    assert res["ok"] is True
    assert res["retries"] == 1
    assert len(res["attempts"]) == 2
    assert res["attempts"][0]["ok"] is False
    assert "no such column" in res["attempts"][0]["error"].lower()
    assert res["execution"]["row_count"] == 2
