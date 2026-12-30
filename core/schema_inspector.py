"""SQLite schema introspection, column profiling, semantic tagging, and ER graph extraction."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _singular_variants(table_name: str) -> Set[str]:
    low = table_name.lower()
    variants = {low}
    if low.endswith("ies") and len(low) > 3:
        variants.add(low[:-3] + "y")
    if low.endswith("es") and len(low) > 2:
        variants.add(low[:-2])
    if low.endswith("s") and len(low) > 1:
        variants.add(low[:-1])
    return variants


def _infer_semantic_tags(
    col_name: str,
    col_type: str,
    is_pk: bool,
    is_fk: bool,
    distinct_count: int,
    row_count: int,
) -> List[str]:
    tags: List[str] = []
    low = col_name.lower()
    tlow = (col_type or "").lower()

    if is_pk:
        tags.append("primary_key")
    if is_fk or (low.endswith("_id") and not is_pk):
        tags.append("foreign_key")
    if any(k in low for k in ("phone", "mobile", "tel", "email", "mail", "id_card", "idcard", "password", "passwd", "secret", "token")):
        tags.append("pii_contact")
    if any(k in low for k in ("created_at", "updated_at", "paid_at", "hired_at", "deleted_at", "date", "time", "_at")):
        tags.append("timestamp")
    if any(k in low for k in ("amount", "price", "fee", "cost", "salary", "budget", "balance", "money")):
        tags.append("money_amount")
    if any(k in low for k in ("qty", "quantity", "stock", "count", "num")):
        tags.append("quantity")
    if any(k in low for k in ("status", "state", "level", "category", "method", "type", "role")) or (
        "text" in tlow and row_count >= 5 and 2 <= distinct_count <= 12 and not is_pk
    ):
        tags.append("status_enum")
    if any(k in low for k in ("name", "title", "username", "order_no", "req_no", "sku", "emp_no")):
        tags.append("name_title")
    return list(dict.fromkeys(tags))


def inspect_database(db_path: Path) -> Dict[str, Any]:
    """Extract full schema metadata, profiling metrics, semantic tags, and ER graph."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    tables_raw = cur.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()

    table_names = [r["name"] for r in tables_raw]
    table_map_by_variant: Dict[str, str] = {}
    for tn in table_names:
        for v in _singular_variants(tn):
            table_map_by_variant.setdefault(v, tn)

    tables_info: List[Dict[str, Any]] = []
    er_edges: List[Dict[str, Any]] = []
    edge_keys: Set[Tuple[str, str, str, str]] = set()
    total_rows = 0
    total_columns = 0

    for trow in tables_raw:
        tname = trow["name"]
        q_table = _quote_ident(tname)

        # Row count
        row_count = cur.execute(f"SELECT COUNT(*) FROM {q_table}").fetchone()[0]
        total_rows += row_count

        # Indexes
        idx_rows = cur.execute(f"PRAGMA index_list({q_table})").fetchall()
        indexes: List[Dict[str, Any]] = []
        indexed_cols: Set[str] = set()
        unique_cols: Set[str] = set()
        for ir in idx_rows:
            idx_name = ir["name"]
            is_unique = bool(ir["unique"])
            icols = [c["name"] for c in cur.execute(f"PRAGMA index_info({_quote_ident(idx_name)})").fetchall() if c["name"]]
            indexes.append({"name": idx_name, "unique": is_unique, "columns": icols})
            if icols:
                indexed_cols.add(icols[0])
                if is_unique and len(icols) == 1:
                    unique_cols.add(icols[0])

        # Declared Foreign Keys
        fk_rows = cur.execute(f"PRAGMA foreign_key_list({q_table})").fetchall()
        declared_fk_cols: Dict[str, Dict[str, str]] = {}
        for fkr in fk_rows:
            from_col = fkr["from"]
            to_table = fkr["table"]
            to_col = fkr["to"] or "id"
            declared_fk_cols[from_col] = {"target_table": to_table, "target_column": to_col}
            ek = (tname, from_col, to_table, to_col)
            if ek not in edge_keys and to_table in table_names:
                edge_keys.add(ek)
                er_edges.append(
                    {
                        "from_table": tname,
                        "from_column": from_col,
                        "to_table": to_table,
                        "to_column": to_col,
                        "declared": True,
                    }
                )

        # Columns + profiling
        col_rows = cur.execute(f"PRAGMA table_info({q_table})").fetchall()
        cols_info: List[Dict[str, Any]] = []
        pk_cols: List[str] = []

        for cr in col_rows:
            cname = cr["name"]
            ctype = cr["type"] or "TEXT"
            notnull = bool(cr["notnull"])
            default_val = cr["dflt_value"]
            is_pk = int(cr["pk"] or 0) > 0
            if is_pk:
                pk_cols.append(cname)
                indexed_cols.add(cname)

            # Inferred FK if not formally declared
            fk_target = declared_fk_cols.get(cname)
            inferred_fk = False
            if not fk_target and not is_pk and cname.lower().endswith("_id"):
                stem = cname.lower()[:-3]
                matched_table = table_map_by_variant.get(stem)
                if matched_table and matched_table != tname:
                    fk_target = {"target_table": matched_table, "target_column": "id"}
                    inferred_fk = True
                    ek = (tname, cname, matched_table, "id")
                    if ek not in edge_keys:
                        edge_keys.add(ek)
                        er_edges.append(
                            {
                                "from_table": tname,
                                "from_column": cname,
                                "to_table": matched_table,
                                "to_column": "id",
                                "declared": False,
                            }
                        )

            q_col = _quote_ident(cname)
            if row_count > 0:
                stats = cur.execute(
                    f"SELECT "
                    f"SUM(CASE WHEN {q_col} IS NULL OR TRIM(CAST({q_col} AS TEXT)) = '' THEN 1 ELSE 0 END), "
                    f"COUNT(DISTINCT {q_col}), "
                    f"MIN({q_col}), "
                    f"MAX({q_col}) "
                    f"FROM {q_table}"
                ).fetchone()
                null_count = int(stats[0] or 0)
                distinct_count = int(stats[1] or 0)
                min_val = stats[2]
                max_val = stats[3]
                samples = [
                    r[0]
                    for r in cur.execute(
                        f"SELECT DISTINCT {q_col} FROM {q_table} WHERE {q_col} IS NOT NULL LIMIT 5"
                    ).fetchall()
                ]
            else:
                null_count = 0
                distinct_count = 0
                min_val = None
                max_val = None
                samples = []

            null_rate = round((null_count / row_count) * 100, 1) if row_count > 0 else 0.0
            tags = _infer_semantic_tags(
                col_name=cname,
                col_type=ctype,
                is_pk=is_pk,
                is_fk=fk_target is not None,
                distinct_count=distinct_count,
                row_count=row_count,
            )

            cols_info.append(
                {
                    "name": cname,
                    "type": ctype,
                    "notnull": notnull,
                    "default": default_val,
                    "is_pk": is_pk,
                    "is_unique": cname in unique_cols or is_pk,
                    "is_indexed": cname in indexed_cols,
                    "is_fk": fk_target is not None,
                    "fk_declared": fk_target is not None and not inferred_fk,
                    "fk_target": fk_target,
                    "null_count": null_count,
                    "null_rate": null_rate,
                    "distinct_count": distinct_count,
                    "min_value": min_val,
                    "max_value": max_val,
                    "samples": samples,
                    "tags": tags,
                }
            )
            total_columns += 1

        # Preview top 5 rows
        preview_rows = [
            list(r) for r in cur.execute(f"SELECT * FROM {q_table} LIMIT 5").fetchall()
        ]
        tables_info.append(
            {
                "name": tname,
                "row_count": row_count,
                "primary_keys": pk_cols,
                "columns": cols_info,
                "indexes": indexes,
                "preview_rows": preview_rows,
                "ddl": trow["sql"] or "",
            }
        )

    conn.close()

    # Build ER layout nodes in a clean grid
    er_nodes = []
    for idx, t in enumerate(tables_info):
        er_nodes.append(
            {
                "id": t["name"],
                "row_count": t["row_count"],
                "columns": [
                    {
                        "name": c["name"],
                        "type": c["type"],
                        "is_pk": c["is_pk"],
                        "is_fk": c["is_fk"],
                        "tags": c["tags"],
                    }
                    for c in t["columns"]
                ],
                "order": idx,
            }
        )

    return {
        "summary": {
            "table_count": len(tables_info),
            "column_count": total_columns,
            "total_rows": total_rows,
            "relation_count": len(er_edges),
        },
        "tables": tables_info,
        "er_graph": {
            "nodes": er_nodes,
            "edges": er_edges,
        },
    }
