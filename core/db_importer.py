"""Isolated SQLite sandbox manager and multi-format importer (.db/.sql/.csv/.xlsx)."""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import openpyxl

from core.demo_dbs import DEMO_CATALOG, ensure_demo_db

SQLITE_MAGIC = b"SQLite format 3\x00"


def _safe_ident(raw: str, fallback: str = "col") -> str:
    cleaned = re.sub(r"[^0-9a-zA-Z_\u4e00-\u9fff]+", "_", (raw or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned


def _decode_text(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _infer_sql_type(values: List[Any]) -> str:
    non_empty = [v for v in values if v is not None and str(v).strip() != ""]
    if not non_empty:
        return "TEXT"
    is_int = True
    is_real = True
    for v in non_empty[:200]:
        s = str(v).strip()
        if is_int:
            try:
                if "." in s or "e" in s.lower():
                    is_int = False
                else:
                    int(s)
            except ValueError:
                is_int = False
        if is_real:
            try:
                float(s)
            except ValueError:
                is_real = False
        if not is_int and not is_real:
            return "TEXT"
    if is_int:
        return "INTEGER"
    if is_real:
        return "REAL"
    return "TEXT"


def _coerce_value(val: Any, col_type: str) -> Any:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if col_type == "INTEGER":
            return int(val)
        if col_type == "REAL":
            return float(val)
        return str(val)
    s = str(val).strip()
    if s == "":
        return None
    if col_type == "INTEGER":
        try:
            return int(s)
        except ValueError:
            return None
    if col_type == "REAL":
        try:
            return float(s)
        except ValueError:
            return None
    return s


def normalize_sql_dialect(sql_text: str) -> Tuple[str, List[str]]:
    """Normalize common MySQL/PostgreSQL DDL & DML syntax for SQLite execution."""
    notes: List[str] = []
    text = sql_text.replace("\r\n", "\n")

    def _apply(pattern: str, repl: str, label: str, flags: int = re.IGNORECASE) -> None:
        nonlocal text
        new_text, count = re.subn(pattern, repl, text, flags=flags)
        if count > 0:
            text = new_text
            notes.append(f"{label} ({count} 处)")

    # Remove MySQL conditional comments /*!40101 ... */;
    _apply(r"/\*![\s\S]*?\*/\s*;?", "", "移除 MySQL 条件注释")
    # Remove dump session directives (full statement matching up to semicolon)
    _apply(r"\b(?:LOCK\s+TABLES|UNLOCK\s+TABLES|USE\s+|CREATE\s+DATABASE\s+|DROP\s+DATABASE\s+)[^;]*;", "", "移除会话/锁表/建库控制指令")
    _apply(r"^\s*SET\s+[^\n;]+;\s*$", "", "移除 SET 会话变量指令", re.IGNORECASE | re.MULTILINE)
    # Remove MySQL table options after closing paren before semicolon
    _apply(r"\)\s*(?:ENGINE|DEFAULT\s+CHARSET|CHARSET|AUTO_INCREMENT|ROW_FORMAT|COLLATE|COMMENT)[^;]*;", ");", "清洗 MySQL 表级属性 (ENGINE/CHARSET/COMMENT)")
    # Normalize PostgreSQL SERIAL / BIGSERIAL -> INTEGER PRIMARY KEY AUTOINCREMENT (avoid dup PK if written separately)
    _apply(r"\b(?:BIGSERIAL|SMALLSERIAL|SERIAL)\s+PRIMARY\s+KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", "转换 PostgreSQL SERIAL 主键")
    _apply(r"\b(?:BIGSERIAL|SMALLSERIAL|SERIAL)\b", "INTEGER", "转换 PostgreSQL SERIAL 类型")
    # Convert MySQL INT(...) [UNSIGNED] [NOT NULL] AUTO_INCREMENT -> INTEGER (drop NOT NULL so rowid-alias PK auto-populates on INSERT)
    _apply(
        r"\b(?:TINYINT|SMALLINT|MEDIUMINT|BIGINT|INT)(?:\s*\(\d+\))?(?:\s+UNSIGNED)?\s+NOT\s+NULL\s+AUTO_INCREMENT\b",
        "INTEGER",
        "转换 MySQL NOT NULL AUTO_INCREMENT 主键列",
    )
    _apply(r"\b(?:TINYINT|SMALLINT|MEDIUMINT|BIGINT|INT)\s*\(\d+\)\s*(?:UNSIGNED\s*)?AUTO_INCREMENT\b", "INTEGER", "转换 MySQL INT AUTO_INCREMENT")
    _apply(r"\b(?:TINYINT|SMALLINT|MEDIUMINT|BIGINT|INT)\s*(?:UNSIGNED\s*)?AUTO_INCREMENT\b", "INTEGER", "转换 MySQL AUTO_INCREMENT")
    # Convert INT(N)/BIGINT/TINYINT etc. to INTEGER so SQLite rowid-alias PK auto-populates on INSERT
    _apply(r"\b(?:TINYINT|SMALLINT|MEDIUMINT|BIGINT|INT)(?:\s*\(\d+\))?\b", "INTEGER", "统一整型声明为 INTEGER（兼容 SQLite 主键自增）")
    _apply(r"\bPRIMARY\s+KEY\s+AUTO_INCREMENT\b", "PRIMARY KEY AUTOINCREMENT", "转换 PRIMARY KEY AUTO_INCREMENT")
    _apply(r"\bAUTO_INCREMENT\b", "", "移除独立 AUTO_INCREMENT（交由 SQLite 主键自增）")
    # Remove UNSIGNED / ZEROFILL / ON UPDATE CURRENT_TIMESTAMP / column COMMENT
    _apply(r"\bUNSIGNED\b", "", "移除 UNSIGNED 修饰符")
    _apply(r"\bON\s+UPDATE\s+CURRENT_TIMESTAMP(?:\(\d*\))?\b", "", "移除 ON UPDATE CURRENT_TIMESTAMP")
    _apply(r"\bCHARACTER\s+SET\s+[a-zA-Z0-9_]+\b", "", "移除列级 CHARACTER SET")
    _apply(r"\bCOLLATE\s+[a-zA-Z0-9_]+\b", "", "移除列级 COLLATE")
    _apply(r"\bCOMMENT\s+'(?:[^'\\]|\\.|'')*'", "", "移除列级 COMMENT")
    # Remove PostgreSQL type casts like ::text, ::integer, ::timestamp
    _apply(r"::[a-zA-Z_][a-zA-Z0-9_ ]*", "", "移除 PostgreSQL ::type 强转")
    # Strip schema prefix public.
    _apply(r"\bpublic\.", "", "移除 PostgreSQL public. 前缀")
    # Backtick identifiers are supported by SQLite; double quotes are too.
    # Fix MySQL escaped quotes inside strings \' -> ''
    if "\\'" in text:
        text = text.replace("\\'", "''")
        notes.append("转换 MySQL 反斜杠转义单引号")
    # Remove trailing KEY / INDEX inline declarations inside CREATE TABLE (common MySQL dump syntax)
    # Keep PRIMARY KEY, FOREIGN KEY, UNIQUE KEY -> convert UNIQUE KEY `idx` (`col`) to UNIQUE (`col`)
    _apply(r"\bUNIQUE\s+KEY\s+[`\"]?[a-zA-Z0-9_]+[`\"]?\s*\(", "UNIQUE (", "转换 MySQL UNIQUE KEY 语法")
    _apply(r",\s*(?:KEY|INDEX|FULLTEXT\s+KEY)\s+[`\"]?[a-zA-Z0-9_]+[`\"]?\s*\([^)]*\)", "", "移除 CREATE TABLE 内联 KEY/INDEX 声明")
    # Convert ENUM(...) -> TEXT
    _apply(r"\bENUM\s*\([^)]*\)", "TEXT", "转换 ENUM 枚举为 TEXT")
    # Convert MySQL boolean / json / datetime aliases
    _apply(r"\bNOW\s*\(\s*\)", "CURRENT_TIMESTAMP", "转换 NOW() 为 CURRENT_TIMESTAMP")
    _apply(r"\bJSONB?\b", "TEXT", "转换 JSON/JSONB 为 TEXT")
    # Remove stray leading comma before closing paren if KEY removal happened on multiline DDL
    text = re.sub(r",\s*\)", "\n)", text)

    return text, notes


def _split_sql_statements(sql_text: str) -> List[str]:
    stmts: List[str] = []
    buf: List[str] = []
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False
    i = 0
    n = len(sql_text)
    while i < n:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                buf.append(ch)
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
            else:
                i += 1
            continue
        if not in_single and not in_double:
            if ch == "-" and nxt == "-":
                in_line_comment = True
                i += 2
                continue
            if ch == "/" and nxt == "*":
                in_block_comment = True
                i += 2
                continue
            if ch == "#":
                in_line_comment = True
                i += 1
                continue
        if ch == "'" and not in_double:
            if in_single and nxt == "'":
                buf.append("''")
                i += 2
                continue
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if ch == ";" and not in_single and not in_double:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class SandboxManager:
    """Manages isolated per-session SQLite database sandboxes."""

    def __init__(self, data_root: Path):
        self.data_root = Path(data_root)
        self.demos_dir = self.data_root / "demos"
        self.sandbox_dir = self.data_root / "sandboxes"
        self.demos_dir.mkdir(parents=True, exist_ok=True)
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)

    def _session_paths(self, session_id: str) -> Tuple[Path, Path, Path]:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{6,48}", session_id or ""):
            raise ValueError("Invalid session_id format.")
        active = self.sandbox_dir / f"{session_id}.db"
        orig = self.sandbox_dir / f"{session_id}.orig.db"
        meta = self.sandbox_dir / f"{session_id}.meta.json"
        return active, orig, meta

    def _save_meta(self, meta_path: Path, data: Dict[str, Any]) -> None:
        meta_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def get_session(self, session_id: str) -> Tuple[Path, Dict[str, Any]]:
        active, _, meta_path = self._session_paths(session_id)
        if not active.exists():
            raise FileNotFoundError(f"Sandbox session not found: {session_id}")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"session_id": session_id}
        return active, meta

    def _finalize_session(
        self,
        session_id: str,
        display_name: str,
        source_type: str,
        notes: List[str] | None = None,
    ) -> Dict[str, Any]:
        active, orig, meta_path = self._session_paths(session_id)
        shutil.copy2(active, orig)
        meta = {
            "session_id": session_id,
            "display_name": display_name,
            "source_type": source_type,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "notes": notes or [],
            "size_bytes": active.stat().st_size,
        }
        self._save_meta(meta_path, meta)
        return meta

    def list_demos(self) -> List[Dict[str, str]]:
        return DEMO_CATALOG

    def load_demo(self, demo_key: str) -> Dict[str, Any]:
        src = ensure_demo_db(demo_key, self.demos_dir)
        info = next((d for d in DEMO_CATALOG if d["key"] == demo_key), {"name": demo_key})
        session_id = f"demo_{demo_key}_{uuid.uuid4().hex[:8]}"
        active, _, _ = self._session_paths(session_id)
        shutil.copy2(src, active)
        return self._finalize_session(
            session_id=session_id,
            display_name=info["name"],
            source_type="demo_sqlite",
            notes=["已创建隔离沙箱副本，可安全试跑增删改查并随时一键重置"],
        )

    def import_sqlite_bytes(self, raw_bytes: bytes, filename: str) -> Dict[str, Any]:
        if len(raw_bytes) < 100 or raw_bytes[:16] != SQLITE_MAGIC:
            raise ValueError("上传的文件不是有效的 SQLite 3 数据库文件（缺少 SQLite format 3 文件头）。")
        session_id = f"db_{uuid.uuid4().hex[:12]}"
        active, _, _ = self._session_paths(session_id)
        active.write_bytes(raw_bytes)
        # Sanity check integrity
        conn = sqlite3.connect(str(active))
        try:
            conn.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 1").fetchall()
        except sqlite3.DatabaseError as exc:
            conn.close()
            active.unlink(missing_ok=True)
            raise ValueError(f"SQLite 文件损坏或格式不受支持: {exc}") from exc
        conn.close()
        return self._finalize_session(
            session_id=session_id,
            display_name=filename or "uploaded.db",
            source_type="sqlite_upload",
            notes=["原文件已复制为隔离沙箱副本，所有测试操作不会影响原始文件"],
        )

    def import_sql_script(self, sql_text: str, filename: str) -> Dict[str, Any]:
        if not (sql_text or "").strip():
            raise ValueError("SQL 脚本内容为空。")
        normalized, notes = normalize_sql_dialect(sql_text)
        statements = _split_sql_statements(normalized)
        if not statements:
            raise ValueError("未在 SQL 脚本中解析到可执行语句。")

        session_id = f"sql_{uuid.uuid4().hex[:12]}"
        active, _, _ = self._session_paths(session_id)
        conn = sqlite3.connect(str(active))
        cur = conn.cursor()
        executed = 0
        skipped: List[str] = []
        try:
            cur.execute("PRAGMA foreign_keys = OFF;")
            for stmt in statements:
                head = stmt.lstrip().upper()
                if head.startswith(("PRAGMA ", "BEGIN", "COMMIT", "SAVEPOINT", "RELEASE ")):
                    continue
                try:
                    cur.execute(stmt)
                    executed += 1
                except sqlite3.Error as exc:
                    skipped.append(f"{stmt[:60].replace(chr(10), ' ')} -> {exc}")
            conn.commit()
            tables = [
                r[0]
                for r in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
        finally:
            conn.close()

        if executed == 0 or not tables:
            active.unlink(missing_ok=True)
            detail = skipped[0] if skipped else "未创建任何数据表"
            raise ValueError(f"SQL 脚本导入失败: {detail}")

        notes.append(f"成功执行 {executed} 条 SQL 语句，建表 {len(tables)} 张")
        if skipped:
            notes.append(f"跳过 {len(skipped)} 条不兼容语句（示例: {skipped[0]}）")

        return self._finalize_session(
            session_id=session_id,
            display_name=filename or "imported.sql",
            source_type="sql_script",
            notes=notes,
        )

    def _create_table_from_rows(
        self,
        conn: sqlite3.Connection,
        table_name: str,
        headers: List[str],
        rows: List[List[Any]],
    ) -> int:
        safe_tbl = _safe_ident(table_name, "sheet_table")
        seen: Dict[str, int] = {}
        cols: List[str] = []
        for idx, h in enumerate(headers, 1):
            base = _safe_ident(str(h) if h is not None else "", f"col_{idx}")
            if base.lower() in seen:
                seen[base.lower()] += 1
                base = f"{base}_{seen[base.lower()]}"
            else:
                seen[base.lower()] = 1
            cols.append(base)

        col_types = []
        for c_idx in range(len(cols)):
            sample = [r[c_idx] if c_idx < len(r) else None for r in rows]
            col_types.append(_infer_sql_type(sample))

        col_defs = ", ".join(f'"{c}" {t}' for c, t in zip(cols, col_types))
        conn.execute(f'DROP TABLE IF EXISTS "{safe_tbl}"')
        conn.execute(f'CREATE TABLE "{safe_tbl}" ({col_defs})')

        placeholders = ", ".join(["?"] * len(cols))
        quoted_cols = ", ".join(f'"{c}"' for c in cols)
        typed_rows = []
        for r in rows:
            typed_rows.append(
                tuple(_coerce_value(r[i] if i < len(r) else None, col_types[i]) for i in range(len(cols)))
            )
        if typed_rows:
            conn.executemany(f'INSERT INTO "{safe_tbl}" ({quoted_cols}) VALUES ({placeholders})', typed_rows)
        return len(typed_rows)

    def import_csv_bytes(self, raw_bytes: bytes, filename: str) -> Dict[str, Any]:
        text = _decode_text(raw_bytes)
        reader = csv.reader(io.StringIO(text))
        all_rows = [r for r in reader if any(cell.strip() for cell in r)]
        if len(all_rows) < 1:
            raise ValueError("CSV 文件为空。")
        headers = all_rows[0]
        data_rows = all_rows[1:]
        table_name = Path(filename or "csv_data.csv").stem

        session_id = f"csv_{uuid.uuid4().hex[:12]}"
        active, _, _ = self._session_paths(session_id)
        conn = sqlite3.connect(str(active))
        try:
            row_count = self._create_table_from_rows(conn, table_name, headers, data_rows)
            conn.commit()
        finally:
            conn.close()
        return self._finalize_session(
            session_id=session_id,
            display_name=filename or "imported.csv",
            source_type="csv_upload",
            notes=[f"已自动推断列类型并导入 {row_count} 行数据到表 {_safe_ident(table_name, 'sheet_table')}"],
        )

    def import_xlsx_bytes(self, raw_bytes: bytes, filename: str) -> Dict[str, Any]:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        session_id = f"xlsx_{uuid.uuid4().hex[:12]}"
        active, _, _ = self._session_paths(session_id)
        conn = sqlite3.connect(str(active))
        imported_sheets: List[str] = []
        total_rows = 0
        try:
            for ws in wb.worksheets:
                rows_iter = list(ws.iter_rows(values_only=True))
                non_empty = [list(r) for r in rows_iter if any(v is not None and str(v).strip() != "" for v in r)]
                if not non_empty:
                    continue
                headers = [str(v) if v is not None else f"col_{i+1}" for i, v in enumerate(non_empty[0])]
                data_rows = non_empty[1:]
                cnt = self._create_table_from_rows(conn, ws.title, headers, data_rows)
                total_rows += cnt
                imported_sheets.append(f"{_safe_ident(ws.title)}({cnt}行)")
            conn.commit()
        finally:
            conn.close()
            wb.close()

        if not imported_sheets:
            active.unlink(missing_ok=True)
            raise ValueError("Excel 文件中未找到包含有效数据的工作表。")
        return self._finalize_session(
            session_id=session_id,
            display_name=filename or "imported.xlsx",
            source_type="xlsx_upload",
            notes=[f"已导入 {len(imported_sheets)} 个工作表（共 {total_rows} 行）: {', '.join(imported_sheets)}"],
        )

    def import_file(self, raw_bytes: bytes, filename: str) -> Dict[str, Any]:
        ext = Path(filename or "").suffix.lower()
        if ext in (".db", ".sqlite", ".sqlite3"):
            return self.import_sqlite_bytes(raw_bytes, filename)
        if ext == ".sql":
            return self.import_sql_script(_decode_text(raw_bytes), filename)
        if ext == ".csv":
            return self.import_csv_bytes(raw_bytes, filename)
        if ext == ".xlsx":
            return self.import_xlsx_bytes(raw_bytes, filename)
        raise ValueError(f"不支持的文件类型 ({ext or '无后缀'})，仅支持 .db / .sqlite / .sqlite3 / .sql / .csv / .xlsx。")

    def reset_sandbox(self, session_id: str) -> Dict[str, Any]:
        active, orig, meta_path = self._session_paths(session_id)
        if not orig.exists():
            raise FileNotFoundError(f"Original snapshot not found for session: {session_id}")
        shutil.copy2(orig, active)
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"session_id": session_id}
        meta["last_reset_at"] = datetime.now(timezone.utc).isoformat()
        self._save_meta(meta_path, meta)
        return meta
