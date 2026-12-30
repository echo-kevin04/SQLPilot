"""Deterministic offline generator for beginner-friendly & QA SQL snippets."""

from __future__ import annotations

from typing import Any, Dict, List


def _q(ident: str) -> str:
    return '"' + str(ident).replace('"', '""') + '"'


def _sql_literal(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return str(val)
    return "'" + str(val).replace("'", "''") + "'"


def _sample_insert_val(col: Dict[str, Any]) -> str:
    cname = col["name"].lower()
    ctype = (col.get("type") or "TEXT").upper()
    if col.get("samples"):
        return _sql_literal(col["samples"][0])
    if "INT" in ctype:
        return "1"
    if "REAL" in ctype or "FLOAT" in ctype or "DOUBLE" in ctype or "DEC" in ctype:
        return "99.90"
    if "email" in cname or "mail" in cname:
        return "'test_user@example.com'"
    if "phone" in cname or "mobile" in cname:
        return "'13800009999'"
    if "status" in cname:
        return "'pending'"
    return f"'sample_{col['name']}'"


def generate_snippets(schema: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Generate categorized, executable SQL templates and plain-Chinese descriptions."""
    snippets: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = schema.get("tables", [])
    edges: List[Dict[str, Any]] = schema.get("er_graph", {}).get("edges", [])
    table_by_name = {t["name"]: t for t in tables}

    seq = 1

    def add(
        category: str,
        title: str,
        prompt_phrase: str,
        description: str,
        sql: str,
        table: str = "",
        risk: str = "safe",
        check_kind: str = "",
        expected: str = "",
    ) -> None:
        nonlocal seq
        snippets.append(
            {
                "id": f"snip_{seq:03d}",
                "category": category,
                "title": title,
                "prompt_phrase": prompt_phrase,
                "description": description,
                "sql": sql.strip(),
                "table": table,
                "risk": risk,
                "check_kind": check_kind,
                "expected": expected,
            }
        )
        seq += 1

    # 1. BASIC QUERIES
    for t in tables:
        tn = t["name"]
        qt = _q(tn)
        cols = t["columns"]
        pk_col = cols[0]["name"] if cols else "rowid"
        for c in cols:
            if c["is_pk"]:
                pk_col = c["name"]
                break

        add(
            category="basic",
            title=f"查看 {tn} 表前 20 条记录",
            prompt_phrase=f"帮我看看 {tn} 表里存了什么数据",
            description=f"快速抽样浏览 {tn} 表（当前共 {t['row_count']} 行）最新或前 20 条记录，适合刚接手数据库时熟悉字段含义。",
            sql=f"SELECT *\nFROM {qt}\nORDER BY {_q(pk_col)} DESC\nLIMIT 20;",
            table=tn,
        )

        # Enum/status filter
        enum_col = next((c for c in cols if "status_enum" in c.get("tags", []) and c.get("samples")), None)
        if enum_col:
            sv = enum_col["samples"][0]
            add(
                category="basic",
                title=f"按 {enum_col['name']} 筛选 {tn} 表",
                prompt_phrase=f"查询 {tn} 中 {enum_col['name']} 等于 {sv} 的记录",
                description=f"按状态或分类字段快速筛选数据。可选示例值: {', '.join(str(x) for x in enum_col['samples'][:5])}。",
                sql=f"SELECT *\nFROM {qt}\nWHERE {_q(enum_col['name'])} = {_sql_literal(sv)}\nLIMIT 50;",
                table=tn,
            )

        # Keyword search
        text_col = next(
            (c for c in cols if "name_title" in c.get("tags", []) and "TEXT" in (c.get("type") or "").upper()),
            None,
        )
        if text_col and text_col.get("samples"):
            kw = str(text_col["samples"][0])[:4]
            add(
                category="basic",
                title=f"模糊搜索 {tn}.{text_col['name']}",
                prompt_phrase=f"在 {tn} 表里模糊搜索包含“{kw}”的记录",
                description=f"使用 LIKE 进行关键字模糊检索，将单引号内的词替换为需要查找的关键字即可。",
                sql=f"SELECT *\nFROM {qt}\nWHERE {_q(text_col['name'])} LIKE {_sql_literal('%' + kw + '%')}\nLIMIT 50;",
                table=tn,
            )

        # Time range filter
        ts_col = next((c for c in cols if "timestamp" in c.get("tags", []) and c.get("max_value")), None)
        if ts_col:
            add(
                category="basic",
                title=f"按时间区间查询 {tn}",
                prompt_phrase=f"查看 {tn} 表在某段时间内的新增数据",
                description=f"基于时间字段 {ts_col['name']}（范围 {ts_col.get('min_value')} ~ {ts_col.get('max_value')}）筛选区间记录。",
                sql=(
                    f"SELECT *\nFROM {qt}\n"
                    f"WHERE {_q(ts_col['name'])} >= {_sql_literal(ts_col.get('min_value'))}\n"
                    f"  AND {_q(ts_col['name'])} <= {_sql_literal(ts_col.get('max_value'))}\n"
                    f"ORDER BY {_q(ts_col['name'])} DESC\nLIMIT 50;"
                ),
                table=tn,
            )

    # 2. MULTI-TABLE JOINS
    for edge in edges:
        ft = edge["from_table"]
        fc = edge["from_column"]
        tt = edge["to_table"]
        tc = edge["to_column"]
        if ft not in table_by_name or tt not in table_by_name:
            continue
        left_cols = [c["name"] for c in table_by_name[ft]["columns"][:5]]
        right_cols = [c["name"] for c in table_by_name[tt]["columns"][:4] if c["name"] != tc]
        select_list = [f"a.{_q(c)} AS {_q(ft + '_' + c)}" for c in left_cols]
        select_list += [f"b.{_q(c)} AS {_q(tt + '_' + c)}" for c in right_cols]
        rel_type = "外键声明" if edge.get("declared") else "字段名推断"
        add(
            category="join",
            title=f"关联查询 {ft} ⟕ {tt}",
            prompt_phrase=f"把 {ft} 表和 {tt} 表的信息连在一起查看",
            description=f"基于 {ft}.{fc} = {tt}.{tc}（{rel_type}）自动生成 LEFT JOIN 联表查询明细。",
            sql=(
                "SELECT\n  "
                + ",\n  ".join(select_list)
                + f"\nFROM {_q(ft)} AS a\n"
                f"LEFT JOIN {_q(tt)} AS b ON a.{_q(fc)} = b.{_q(tc)}\n"
                "LIMIT 50;"
            ),
            table=ft,
        )

    # 3. ANALYTICS & GROUP BY
    for t in tables:
        tn = t["name"]
        qt = _q(tn)
        cols = t["columns"]
        enum_col = next((c for c in cols if "status_enum" in c.get("tags", [])), None)
        money_col = next((c for c in cols if "money_amount" in c.get("tags", [])), None)
        ts_col = next((c for c in cols if "timestamp" in c.get("tags", [])), None)

        if enum_col and money_col:
            add(
                category="analytics",
                title=f"按 {enum_col['name']} 统计 {tn} 数量与总额",
                prompt_phrase=f"统计不同 {enum_col['name']} 下的订单数与金额汇总",
                description="常用经营/测试对账聚合语句，同时返回记录数、总金额、平均值。",
                sql=(
                    f"SELECT\n  {_q(enum_col['name'])},\n"
                    f"  COUNT(*) AS record_count,\n"
                    f"  ROUND(SUM({_q(money_col['name'])}), 2) AS sum_amount,\n"
                    f"  ROUND(AVG({_q(money_col['name'])}), 2) AS avg_amount\n"
                    f"FROM {qt}\n"
                    f"GROUP BY {_q(enum_col['name'])}\n"
                    f"ORDER BY record_count DESC;"
                ),
                table=tn,
            )
        elif enum_col:
            add(
                category="analytics",
                title=f"按 {enum_col['name']} 分组计数 ({tn})",
                prompt_phrase=f"统计 {tn} 表里每种 {enum_col['name']} 各有多少条",
                description="按分类或状态维度汇总记录数量并降序排列。",
                sql=(
                    f"SELECT {_q(enum_col['name'])}, COUNT(*) AS record_count\n"
                    f"FROM {qt}\n"
                    f"GROUP BY {_q(enum_col['name'])}\n"
                    f"ORDER BY record_count DESC;"
                ),
                table=tn,
            )

        if money_col:
            add(
                category="analytics",
                title=f"{tn} 按 {money_col['name']} Top 10 排行",
                prompt_phrase=f"找出 {tn} 表中 {money_col['name']} 最高的 10 条数据",
                description="用于快速定位大额订单、高价商品或异常极值记录。",
                sql=(
                    f"SELECT *\nFROM {qt}\n"
                    f"ORDER BY {_q(money_col['name'])} DESC\n"
                    f"LIMIT 10;"
                ),
                table=tn,
            )

        if ts_col:
            add(
                category="analytics",
                title=f"{tn} 按日期趋势统计",
                prompt_phrase=f"按天统计 {tn} 表的新增记录数",
                description=f"截取 {ts_col['name']} 前 10 位日期字符进行按日分组趋势统计。",
                sql=(
                    f"SELECT SUBSTR(CAST({_q(ts_col['name'])} AS TEXT), 1, 10) AS stat_date,\n"
                    f"       COUNT(*) AS daily_count\n"
                    f"FROM {qt}\n"
                    f"WHERE {_q(ts_col['name'])} IS NOT NULL\n"
                    f"GROUP BY stat_date\n"
                    f"ORDER BY stat_date DESC\n"
                    f"LIMIT 30;"
                ),
                table=tn,
            )

    # 4. QA DATA INTEGRITY AUDIT CHECKS (also executed by run_qa_audit)
    for edge in edges:
        ft = edge["from_table"]
        fc = edge["from_column"]
        tt = edge["to_table"]
        tc = edge["to_column"]
        if ft not in table_by_name or tt not in table_by_name:
            continue
        add(
            category="qa_audit",
            title=f"[外键一致性] {ft}.{fc} 孤儿记录检测",
            prompt_phrase=f"检查 {ft} 表中有没有关联不到 {tt} 表的脏数据",
            description=f"验证所有非空的 {ft}.{fc} 是否都能在 {tt}.{tc} 中找到主表记录（孤儿外键应为 0 条）。",
            sql=(
                f"SELECT a.*\nFROM {_q(ft)} AS a\n"
                f"LEFT JOIN {_q(tt)} AS b ON a.{_q(fc)} = b.{_q(tc)}\n"
                f"WHERE a.{_q(fc)} IS NOT NULL AND b.{_q(tc)} IS NULL;"
            ),
            table=ft,
            check_kind="orphan_fk",
            expected="0 条孤儿记录",
        )

    for t in tables:
        tn = t["name"]
        qt = _q(tn)
        for c in t["columns"]:
            cn = c["name"]
            qc = _q(cn)
            low = cn.lower()
            tags = c.get("tags", [])

            # Check duplicate business unique keys (email, order_no, sku, emp_no, username, req_no)
            if any(k in low for k in ("email", "order_no", "sku", "emp_no", "req_no", "username", "dept_code", "role_code")):
                add(
                    category="qa_audit",
                    title=f"[唯一性检查] {tn}.{cn} 重复值检测",
                    prompt_phrase=f"检查 {tn} 表的 {cn} 字段有没有重复数据",
                    description=f"业务关键标识列 {cn} 通常不应出现重复，用于测试并发注册或幂等防重是否生效。",
                    sql=(
                        f"SELECT {qc}, COUNT(*) AS dup_count\nFROM {qt}\n"
                        f"WHERE {qc} IS NOT NULL AND TRIM(CAST({qc} AS TEXT)) != ''\n"
                        f"GROUP BY {qc}\nHAVING COUNT(*) > 1;"
                    ),
                    table=tn,
                    check_kind="duplicate_key",
                    expected="0 组重复值",
                )

            # Check NULL / blank in required or key columns
            if (c.get("notnull") and not c.get("is_pk")) or any(k in low for k in ("email", "phone", "mobile")):
                add(
                    category="qa_audit",
                    title=f"[空值检查] {tn}.{cn} 缺失/空白记录",
                    prompt_phrase=f"找出 {tn} 表中 {cn} 为空或空字符串的异常记录",
                    description="校验必填或联系字段是否存在 NULL、空字符串或纯空格数据。",
                    sql=(
                        f"SELECT *\nFROM {qt}\n"
                        f"WHERE {qc} IS NULL OR TRIM(CAST({qc} AS TEXT)) = '';"
                    ),
                    table=tn,
                    check_kind="null_blank",
                    expected="0 条空值记录",
                )

            # Check negative values on money or quantity columns
            if "money_amount" in tags or "quantity" in tags:
                add(
                    category="qa_audit",
                    title=f"[边界值检查] {tn}.{cn} 负数异常检测",
                    prompt_phrase=f"检查 {tn} 表里有没有 {cn} 小于 0 的异常记录",
                    description="检测金额、单价、库存、数量等非负业务字段是否出现负数越界脏数据。",
                    sql=(
                        f"SELECT *\nFROM {qt}\n"
                        f"WHERE {qc} < 0;"
                    ),
                    table=tn,
                    check_kind="negative_boundary",
                    expected="0 条负数记录",
                )

    # 5. DML / DDL SAFE TEMPLATES (for beginners & QA test-data prep)
    for t in tables:
        tn = t["name"]
        qt = _q(tn)
        cols = t["columns"]
        pk_col = next((c for c in cols if c["is_pk"]), cols[0] if cols else None)
        insert_cols = [c for c in cols if not (c["is_pk"] and "INT" in (c.get("type") or "").upper())]
        if insert_cols:
            col_names = ", ".join(_q(c["name"]) for c in insert_cols)
            col_vals = ", ".join(_sample_insert_val(c) for c in insert_cols)
            add(
                category="dml_ddl",
                title=f"[测试造数] 向 {tn} 插入一条样本数据",
                prompt_phrase=f"给我一段往 {tn} 表新增数据的 SQL 代码",
                description="基于表字段类型与示例值自动生成的 INSERT 模板，可在隔离沙箱内安全执行。",
                sql=f"INSERT INTO {qt} ({col_names})\nVALUES ({col_vals});",
                table=tn,
                risk="write",
            )

        if pk_col:
            target_col = next((c for c in cols if not c["is_pk"]), pk_col)
            add(
                category="dml_ddl",
                title=f"[安全修改] 按主键更新 {tn}.{target_col['name']}",
                prompt_phrase=f"怎么安全地修改 {tn} 表中某一行的数据",
                description="严格带 WHERE 主键条件，避免误更新全表。请将占位主键 1 替换为实际目标值。",
                sql=(
                    f"UPDATE {qt}\n"
                    f"SET {_q(target_col['name'])} = {_sample_insert_val(target_col)}\n"
                    f"WHERE {_q(pk_col['name'])} = 999999;"
                ),
                table=tn,
                risk="write",
            )
            add(
                category="dml_ddl",
                title=f"[安全删除] 按主键删除 {tn} 指定行",
                prompt_phrase=f"怎么删除 {tn} 表里指定的一条测试数据",
                description="带 WHERE 主键条件精准删除；执行无 WHERE 的 DELETE 会被 SQLPilot 安全护栏拦截。",
                sql=(
                    f"-- 执行前建议先用 SELECT 确认目标行\n"
                    f"DELETE FROM {qt}\n"
                    f"WHERE {_q(pk_col['name'])} = 999999;"
                ),
                table=tn,
                risk="write",
            )

        add(
            category="dml_ddl",
            title=f"[表结构维护] 给 {tn} 新增字段",
            prompt_phrase=f"怎么在 {tn} 表里新增一个备注字段",
            description="标准的 ALTER TABLE ADD COLUMN 模板，支持随时点击顶部“重置沙箱”还原。",
            sql=f"ALTER TABLE {qt}\nADD COLUMN \"qa_remark\" TEXT DEFAULT '';",
            table=tn,
            risk="ddl",
        )

        # Suggest index on unindexed FK column
        unindexed_fk = next((c for c in cols if c.get("is_fk") and not c.get("is_indexed")), None)
        if unindexed_fk:
            cn = unindexed_fk["name"]
            add(
                category="dml_ddl",
                title=f"[索引优化] 为 {tn}.{cn} 创建索引",
                prompt_phrase=f"{tn} 表关联查询慢，怎么给 {cn} 加索引",
                description=f"检测到外键列 {tn}.{cn} 尚无索引，创建索引后可在 EXPLAIN QUERY PLAN 中验证全表扫描转为索引检索。",
                sql=f"CREATE INDEX {_q(f'idx_{tn}_{cn}')}\nON {qt} ({_q(cn)});",
                table=tn,
                risk="ddl",
            )

    return snippets
