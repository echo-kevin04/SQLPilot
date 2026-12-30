"""Safe SQL sandbox executor, EXPLAIN QUERY PLAN analyzer, QA audit runner, and CSV/XLSX exporter."""

from __future__ import annotations

import csv
import io
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import openpyxl
from openpyxl.styles import Font, PatternFill

from core.snippet_generator import generate_snippets


def _strip_comments_and_strings(sql: str) -> str:
    """Remove comments and string literals before safety keyword analysis."""
    s = re.sub(r"--[^\n]*", " ", sql)
    s = re.sub(r"/\*[\s\S]*?\*/", " ", s)
    s = re.sub(r"'(?:''|[^'])*'", "''", s)
    return s.strip()


def check_sql_safety(sql: str, allow_dangerous: bool = False) -> Dict[str, Any]:
    """Inspect SQL for destructive operations lacking guardrails."""
    cleaned = _strip_comments_and_strings(sql or "")
    if not cleaned:
        return {"blocked": True, "risk_level": "invalid", "reason": "SQL 语句为空。"}

    statements = [st.strip() for st in cleaned.split(";") if st.strip()]
    for st in statements:
        upper = re.sub(r"\s+", " ", st.upper())

        if re.match(r"^(DROP\s+TABLE|DROP\s+DATABASE|DROP\s+VIEW|DROP\s+INDEX)\b", upper):
            if not allow_dangerous:
                return {
                    "blocked": True,
                    "risk_level": "high",
                    "reason": "检测到 DROP 删表/删对象语句，已在安全模式下拦截。如确需在沙箱演示，请勾选“允许高危语句”。",
                }
        if re.match(r"^TRUNCATE\b", upper) and not allow_dangerous:
            return {
                "blocked": True,
                "risk_level": "high",
                "reason": "检测到 TRUNCATE 清空表语句，已在安全模式下拦截。",
            }
        if re.match(r"^ATTACH\b", upper):
            return {
                "blocked": True,
                "risk_level": "critical",
                "reason": "禁止执行 ATTACH 挂载外部数据库文件，防止越权访问宿主文件。",
            }
        if re.match(r"^DELETE\b", upper) and " WHERE " not in f" {upper} ":
            if not allow_dangerous:
                return {
                    "blocked": True,
                    "risk_level": "high",
                    "reason": "安全护栏已拦截：检测到不带 WHERE 条件的 DELETE 语句，这会清空整张表数据。建议补充 WHERE 条件（例如 WHERE id = 1）。",
                }
        if re.match(r"^UPDATE\b", upper) and " WHERE " not in f" {upper} ":
            if not allow_dangerous:
                return {
                    "blocked": True,
                    "risk_level": "high",
                    "reason": "安全护栏已拦截：检测到不带 WHERE 条件的 UPDATE 语句，这会批量覆盖整张表数据。建议补充 WHERE 条件。",
                }

    head = statements[0].upper()
    is_read = head.startswith(("SELECT", "WITH", "PRAGMA", "EXPLAIN"))
    return {
        "blocked": False,
        "risk_level": "safe" if is_read else "write",
        "statement_count": len(statements),
        "is_read": is_read,
        "reason": "",
    }


def _analyze_query_plan(cur: sqlite3.Cursor, sql: str) -> Tuple[List[str], List[str]]:
    plan_lines: List[str] = []
    hints: List[str] = []
    stripped = _strip_comments_and_strings(sql).rstrip(";").strip()
    if not stripped.upper().startswith(("SELECT", "WITH")):
        return plan_lines, hints
    if ";" in stripped:
        return plan_lines, hints
    try:
        rows = cur.execute(f"EXPLAIN QUERY PLAN {stripped}").fetchall()
        for r in rows:
            detail = str(r[-1])
            plan_lines.append(detail)
            up = detail.upper()
            if up.startswith("SCAN ") and "USING COVERING INDEX" not in up:
                if " WHERE " in f" {stripped.upper()} " or " JOIN " in f" {stripped.upper()} ":
                    hints.append(f"性能提示：检测到全表扫描（{detail}），大数据量下建议为 WHERE/JOIN 条件列建立索引。")
            elif "USING INDEX" in up or "USING COVERING INDEX" in up or "USING INTEGER PRIMARY KEY" in up:
                hints.append(f"命中索引：{detail}")
    except sqlite3.Error:
        pass
    return plan_lines, list(dict.fromkeys(hints))


def execute_sql(
    db_path: Path,
    sql: str,
    allow_dangerous: bool = False,
    row_limit: int = 500,
) -> Dict[str, Any]:
    """Execute SQL inside the isolated sandbox with safety guardrails and query-plan profiling."""
    safety = check_sql_safety(sql, allow_dangerous=allow_dangerous)
    if safety["blocked"]:
        return {
            "ok": False,
            "blocked": True,
            "risk_level": safety["risk_level"],
            "error": safety["reason"],
            "columns": [],
            "rows": [],
            "row_count": 0,
            "elapsed_ms": 0.0,
            "query_plan": [],
            "hints": [],
        }

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    t0 = time.perf_counter()
    try:
        cur.execute("PRAGMA foreign_keys = ON;")
        plan_lines, hints = _analyze_query_plan(cur, sql)

        # Support single statement returning rows vs multi-statement scripts
        cleaned_stmts = [st.strip() for st in sql.split(";") if _strip_comments_and_strings(st)]
        if len(cleaned_stmts) == 1:
            cur.execute(cleaned_stmts[0])
            if cur.description is not None:
                columns = [d[0] for d in cur.description]
                fetched = cur.fetchmany(row_limit + 1)
                truncated = len(fetched) > row_limit
                rows = [list(r) for r in fetched[:row_limit]]
                affected = len(rows)
            else:
                conn.commit()
                columns = ["status", "affected_rows"]
                affected = max(0, cur.rowcount)
                rows = [["执行成功（沙箱内已生效，可随时重置）", affected]]
                truncated = False
        else:
            last_cols: List[str] = []
            last_rows: List[List[Any]] = []
            total_changes_before = conn.total_changes
            for st in cleaned_stmts:
                cur.execute(st)
                if cur.description is not None:
                    last_cols = [d[0] for d in cur.description]
                    last_rows = [list(r) for r in cur.fetchmany(row_limit)]
            conn.commit()
            if last_cols:
                columns = last_cols
                rows = last_rows
                affected = len(rows)
                truncated = False
            else:
                affected = conn.total_changes - total_changes_before
                columns = ["status", "statements_executed", "affected_rows"]
                rows = [["批量执行成功（沙箱内已生效）", len(cleaned_stmts), affected]]
                truncated = False

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "ok": True,
            "blocked": False,
            "risk_level": safety["risk_level"],
            "is_read": safety.get("is_read", True),
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "affected_rows": affected,
            "truncated": truncated,
            "elapsed_ms": elapsed_ms,
            "query_plan": plan_lines,
            "hints": hints,
        }
    except sqlite3.Error as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "ok": False,
            "blocked": False,
            "risk_level": safety["risk_level"],
            "error": str(exc),
            "columns": [],
            "rows": [],
            "row_count": 0,
            "elapsed_ms": elapsed_ms,
            "query_plan": [],
            "hints": [],
        }
    finally:
        conn.close()


def run_qa_audit(db_path: Path, schema: Dict[str, Any]) -> Dict[str, Any]:
    """Execute all QA data-integrity audit queries against the active sandbox."""
    snippets = [s for s in generate_snippets(schema) if s["category"] == "qa_audit"]
    findings: List[Dict[str, Any]] = []
    passed = 0
    failed = 0
    errors = 0

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    try:
        for s in snippets:
            try:
                cur.execute(s["sql"])
                cols = [d[0] for d in (cur.description or [])]
                all_rows = cur.fetchall()
                issue_count = len(all_rows)
                status = "PASS" if issue_count == 0 else "FAIL"
                if status == "PASS":
                    passed += 1
                else:
                    failed += 1
                findings.append(
                    {
                        "id": s["id"],
                        "table": s["table"],
                        "check_kind": s.get("check_kind", "integrity"),
                        "title": s["title"],
                        "description": s["description"],
                        "expected": s.get("expected", "0 条异常"),
                        "status": status,
                        "issue_count": issue_count,
                        "sql": s["sql"],
                        "sample_columns": cols,
                        "sample_rows": [list(r) for r in all_rows[:5]],
                    }
                )
            except sqlite3.Error as exc:
                errors += 1
                findings.append(
                    {
                        "id": s["id"],
                        "table": s["table"],
                        "check_kind": s.get("check_kind", "integrity"),
                        "title": s["title"],
                        "description": s["description"],
                        "expected": s.get("expected", "0 条异常"),
                        "status": "ERROR",
                        "issue_count": 0,
                        "sql": s["sql"],
                        "error": str(exc),
                        "sample_columns": [],
                        "sample_rows": [],
                    }
                )
    finally:
        conn.close()

    total = passed + failed + errors
    health_score = round((passed / total) * 100, 1) if total > 0 else 100.0
    # Sort failures first for QA visibility
    findings.sort(key=lambda x: (0 if x["status"] == "FAIL" else 1 if x["status"] == "ERROR" else 2, -x["issue_count"]))

    return {
        "total_checks": total,
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "health_score": health_score,
        "findings": findings,
    }


def export_rows_csv(columns: List[str], rows: List[List[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    for r in rows:
        writer.writerow(["" if v is None else v for v in r])
    return buf.getvalue().encode("utf-8-sig")


def export_rows_xlsx(columns: List[str], rows: List[List[Any]], sheet_name: str = "QueryResult") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\\/*?:\[\]]", "_", sheet_name)[:31] or "QueryResult"

    header_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    header_font = Font(bold=True, color="1E1B4B")
    for c_idx, col in enumerate(columns, 1):
        cell = ws.cell(row=1, column=c_idx, value=str(col))
        cell.fill = header_fill
        cell.font = header_font

    for r_idx, row in enumerate(rows, 2):
        for c_idx, val in enumerate(row, 1):
            ws.cell(row=r_idx, column=c_idx, value=val)

    for col_cells in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col_cells[:100]), default=8)
        ws.column_dimensions[col_cells[0].column_letter].width = min(max(max_len + 4, 12), 48)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
