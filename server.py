"""SQLPilot local HTTP server (REST API + static frontend)."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import unquote, urlparse

from core.ai_assistant import ai_diagnose_schema, nl2sql_with_self_correction
from core.db_importer import SandboxManager
from core.schema_inspector import inspect_database
from core.snippet_generator import generate_snippets
from core.sql_executor import execute_sql, export_rows_csv, export_rows_xlsx, run_qa_audit

APP_ROOT = Path(__file__).resolve().parent
WEB_DIR = APP_ROOT / "web"
DATA_DIR = APP_ROOT / "data"

SANDBOX = SandboxManager(DATA_DIR)
MAX_UPLOAD_BYTES = 30 * 1024 * 1024  # 30 MB


def _json_bytes(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")


class SQLPilotHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = _json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, body: bytes, content_type: str, download_name: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if download_name:
            safe_name = re.sub(r'[^a-zA-Z0-9._-]', "_", download_name)
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        if length > MAX_UPLOAD_BYTES * 2:
            raise ValueError("请求体超过大小限制（30MB）。")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, req_path: str) -> None:
        rel = "index.html" if req_path in ("/", "") else req_path.lstrip("/")
        if ".." in rel:
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden path"})
            return
        file_path = (WEB_DIR / rel).resolve()
        if not str(file_path).startswith(str(WEB_DIR.resolve())) or not file_path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return
        ctype = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send_bytes(HTTPStatus.OK, file_path.read_bytes(), ctype)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"ok": True, "service": "SQLPilot", "version": "1.0.0"})
                return
            if path == "/api/demos":
                self._send_json(HTTPStatus.OK, {"ok": True, "demos": SANDBOX.list_demos()})
                return
            m_schema = re.fullmatch(r"/api/session/([a-zA-Z0-9_-]+)/schema", path)
            if m_schema:
                db_path, meta = SANDBOX.get_session(m_schema.group(1))
                schema = inspect_database(db_path)
                self._send_json(HTTPStatus.OK, {"ok": True, "session": meta, "schema": schema})
                return
            m_snip = re.fullmatch(r"/api/session/([a-zA-Z0-9_-]+)/snippets", path)
            if m_snip:
                db_path, meta = SANDBOX.get_session(m_snip.group(1))
                schema = inspect_database(db_path)
                snippets = generate_snippets(schema)
                self._send_json(HTTPStatus.OK, {"ok": True, "session": meta, "snippets": snippets})
                return
            if path.startswith("/api/"):
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown API endpoint: {path}"})
                return
            self._serve_static(path)
        except FileNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/demos/load":
                body = self._read_json()
                key = str(body.get("key") or "ecommerce_orders")
                meta = SANDBOX.load_demo(key)
                db_path, _ = SANDBOX.get_session(meta["session_id"])
                schema = inspect_database(db_path)
                snippets = generate_snippets(schema)
                self._send_json(HTTPStatus.OK, {"ok": True, "session": meta, "schema": schema, "snippets": snippets})
                return

            if path == "/api/import":
                body = self._read_json()
                filename = str(body.get("filename") or "uploaded.db")
                b64 = str(body.get("content_base64") or "")
                if not b64:
                    raise ValueError("缺少文件内容 content_base64。")
                if "," in b64 and b64.startswith("data:"):
                    b64 = b64.split(",", 1)[1]
                raw_bytes = base64.b64decode(b64)
                if len(raw_bytes) > MAX_UPLOAD_BYTES:
                    raise ValueError("上传文件超过 30MB 限制。")
                meta = SANDBOX.import_file(raw_bytes, filename)
                db_path, _ = SANDBOX.get_session(meta["session_id"])
                schema = inspect_database(db_path)
                snippets = generate_snippets(schema)
                self._send_json(HTTPStatus.OK, {"ok": True, "session": meta, "schema": schema, "snippets": snippets})
                return

            m = re.fullmatch(r"/api/session/([a-zA-Z0-9_-]+)/([a-z0-9_/-]+)", path)
            if not m:
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown API endpoint: {path}"})
                return

            sid, action = m.group(1), m.group(2)
            body = self._read_json()

            if action == "execute":
                db_path, _ = SANDBOX.get_session(sid)
                sql = str(body.get("sql") or "")
                allow_dangerous = bool(body.get("allow_dangerous", False))
                row_limit = min(max(int(body.get("row_limit") or 500), 1), 2000)
                result = execute_sql(db_path, sql, allow_dangerous=allow_dangerous, row_limit=row_limit)
                self._send_json(HTTPStatus.OK, result)
                return

            if action == "qa-audit":
                db_path, _ = SANDBOX.get_session(sid)
                schema = inspect_database(db_path)
                audit = run_qa_audit(db_path, schema)
                self._send_json(HTTPStatus.OK, {"ok": True, "audit": audit})
                return

            if action == "reset":
                meta = SANDBOX.reset_sandbox(sid)
                db_path, _ = SANDBOX.get_session(sid)
                schema = inspect_database(db_path)
                snippets = generate_snippets(schema)
                self._send_json(HTTPStatus.OK, {"ok": True, "session": meta, "schema": schema, "snippets": snippets})
                return

            if action == "export":
                fmt = str(body.get("format") or "csv").lower()
                columns = list(body.get("columns") or [])
                rows = list(body.get("rows") or [])
                if not columns and body.get("sql"):
                    db_path, _ = SANDBOX.get_session(sid)
                    res = execute_sql(db_path, str(body["sql"]), allow_dangerous=False, row_limit=2000)
                    if not res["ok"]:
                        self._send_json(HTTPStatus.BAD_REQUEST, res)
                        return
                    columns = res["columns"]
                    rows = res["rows"]
                if fmt == "xlsx":
                    data = export_rows_xlsx(columns, rows, sheet_name="SQLPilotResult")
                    self._send_bytes(
                        HTTPStatus.OK,
                        data,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "sqlpilot_result.xlsx",
                    )
                else:
                    data = export_rows_csv(columns, rows)
                    self._send_bytes(HTTPStatus.OK, data, "text/csv; charset=utf-8", "sqlpilot_result.csv")
                return

            if action == "ai/nl2sql":
                db_path, _ = SANDBOX.get_session(sid)
                schema = inspect_database(db_path)
                res = nl2sql_with_self_correction(
                    db_path=db_path,
                    schema=schema,
                    question=str(body.get("question") or ""),
                    api_key=str(body.get("api_key") or ""),
                    base_url=str(body.get("base_url") or "https://api.deepseek.com/v1"),
                    model=str(body.get("model") or "deepseek-chat"),
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if action == "ai/diagnose":
                db_path, _ = SANDBOX.get_session(sid)
                schema = inspect_database(db_path)
                audit = run_qa_audit(db_path, schema)
                res = ai_diagnose_schema(
                    schema=schema,
                    qa_audit=audit,
                    api_key=str(body.get("api_key") or ""),
                    base_url=str(body.get("base_url") or "https://api.deepseek.com/v1"),
                    model=str(body.get("model") or "deepseek-chat"),
                )
                self._send_json(HTTPStatus.OK, res)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown session action: {action}"})
        except FileNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": str(exc)})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})


def create_server(host: str = "127.0.0.1", port: int = 8780) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), SQLPilotHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="SQLPilot local server")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8780")))
    args = parser.parse_args()
    server = create_server(args.host, args.port)
    print(f"SQLPilot server running at http://{args.host}:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
