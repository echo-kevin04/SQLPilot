"""Programmatic generators for realistic demo SQLite databases.

Both databases intentionally contain a small number of realistic dirty-data
anomalies so SQLPilot's QA Data Integrity Audit produces concrete findings
immediately on first load.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

DEMO_CATALOG: List[Dict[str, str]] = [
    {
        "key": "ecommerce_orders",
        "name": "电商交易订单库 (ecommerce_orders)",
        "description": "含用户、商品、订单、订单明细、支付流水 5 张表及 200+ 行数据，内置孤儿外键、重复邮箱、负金额、空必填项等测试异常。",
        "filename": "ecommerce_orders.db",
    },
    {
        "key": "enterprise_rbac",
        "name": "企业权限审批库 (enterprise_rbac)",
        "description": "含部门、员工、角色、审批单、审计日志 5 张表及 180+ 行数据，内置越权/孤儿审批单、重复工号、异常金额与缺失手机号样本。",
        "filename": "enterprise_rbac.db",
    },
]


def _seed_ecommerce_orders(db_path: Path) -> None:
    if db_path.exists():
        db_path.unlink()
    rng = random.Random(20261229)
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute("PRAGMA foreign_keys = OFF;")

    cur.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT,
            phone TEXT,
            member_level TEXT NOT NULL DEFAULT 'standard',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL
        );

        CREATE TABLE products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL,
            stock_qty INTEGER NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_no TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            total_amount REAL NOT NULL,
            discount_amount REAL NOT NULL DEFAULT 0.0,
            shipping_city TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (product_id) REFERENCES products(id)
        );

        CREATE TABLE payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            payment_method TEXT NOT NULL,
            paid_amount REAL NOT NULL,
            payment_status TEXT NOT NULL,
            paid_at TEXT,
            FOREIGN KEY (order_id) REFERENCES orders(id)
        );

        CREATE INDEX idx_orders_user_id ON orders(user_id);
        CREATE INDEX idx_orders_status ON orders(status);
        CREATE INDEX idx_items_order_id ON order_items(order_id);
        """
    )

    base_dt = datetime(2026, 9, 1, 9, 0, 0)
    cities = ["北京", "上海", "广州", "深圳", "杭州", "成都", "武汉", "南京"]
    levels = ["standard", "silver", "gold", "vip"]

    users_rows = []
    for i in range(1, 36):
        ts = (base_dt + timedelta(days=i * 2, hours=rng.randint(0, 12))).strftime("%Y-%m-%d %H:%M:%S")
        email = f"user{i:02d}@shop-demo.example"
        phone = f"138{i:04d}{rng.randint(1000, 9999)}"
        status = "active" if i % 9 != 0 else "frozen"
        users_rows.append((f"buyer_{i:02d}", email, phone, rng.choice(levels), status, ts))

    # Planted dirty data in users: duplicate email & NULL email
    users_rows.append(("buyer_dup", "user05@shop-demo.example", "13900001111", "standard", "active", "2026-11-18 10:12:00"))
    users_rows.append(("buyer_null_mail", None, "13900002222", "silver", "active", "2026-11-19 14:30:00"))
    cur.executemany(
        "INSERT INTO users(username, email, phone, member_level, status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        users_rows,
    )

    categories = ["数码配件", "办公外设", "家居生活", "服饰鞋包", "运动户外"]
    product_rows = []
    for i in range(1, 26):
        ts = (base_dt + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
        price = round(rng.uniform(29.0, 1299.0), 2)
        stock = rng.randint(5, 200)
        product_rows.append((f"SKU-{i:04d}", f"演示商品-{i:02d}", categories[i % len(categories)], price, stock, 1, ts))
    # Planted dirty data: negative price & negative stock
    product_rows.append(("SKU-ERR1", "异常负价商品", "数码配件", -49.9, 10, 1, "2026-11-20 09:00:00"))
    product_rows.append(("SKU-ERR2", "异常负库存商品", "办公外设", 199.0, -5, 0, "2026-11-21 09:00:00"))
    cur.executemany(
        "INSERT INTO products(sku, title, category, price, stock_qty, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        product_rows,
    )

    statuses = ["paid", "shipped", "completed", "pending", "cancelled", "refunded"]
    order_rows = []
    for i in range(1, 81):
        uid = rng.randint(1, 35)
        st = rng.choices(statuses, weights=[22, 18, 28, 14, 10, 8], k=1)[0]
        total = round(rng.uniform(49.0, 2400.0), 2)
        discount = round(min(total * 0.2, rng.choice([0.0, 10.0, 20.0, 50.0, 100.0])), 2)
        ts = (base_dt + timedelta(days=rng.randint(1, 110), hours=rng.randint(0, 23), minutes=rng.randint(0, 59))).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        order_rows.append((f"ORD2026{i:05d}", uid, st, total, discount, rng.choice(cities), ts))
    # Planted dirty data: orphan user_id & negative total_amount & duplicate order_no
    order_rows.append(("ORD20269901", 9999, "paid", 320.0, 0.0, "上海", "2026-12-01 11:20:00"))
    order_rows.append(("ORD20269902", 3, "refunded", -128.5, 0.0, "北京", "2026-12-02 15:40:00"))
    order_rows.append(("ORD202600001", 4, "pending", 88.0, 0.0, "杭州", "2026-12-03 08:10:00"))
    cur.executemany(
        "INSERT INTO orders(order_no, user_id, status, total_amount, discount_amount, shipping_city, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        order_rows,
    )

    item_rows = []
    for oid in range(1, 81):
        for _ in range(rng.randint(1, 2)):
            pid = rng.randint(1, 25)
            qty = rng.randint(1, 4)
            unit = round(rng.uniform(25.0, 500.0), 2)
            item_rows.append((oid, pid, qty, unit))
    # Planted dirty data: orphan product_id
    item_rows.append((1, 8888, 1, 99.0))
    cur.executemany(
        "INSERT INTO order_items(order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)",
        item_rows,
    )

    methods = ["wechat_pay", "alipay", "bank_card", "balance"]
    pay_rows = []
    for oid in range(1, 70):
        st = "success" if oid % 11 != 0 else "failed"
        amt = round(rng.uniform(49.0, 2000.0), 2)
        paid_at = (base_dt + timedelta(days=rng.randint(2, 112))).strftime("%Y-%m-%d %H:%M:%S") if st == "success" else None
        pay_rows.append((oid, rng.choice(methods), amt, st, paid_at))
    # Planted dirty data: orphan order_id payment & negative paid_amount
    pay_rows.append((7777, "alipay", 260.0, "success", "2026-12-05 19:00:00"))
    pay_rows.append((2, "wechat_pay", -20.0, "refunded", "2026-12-06 09:15:00"))
    cur.executemany(
        "INSERT INTO payments(order_id, payment_method, paid_amount, payment_status, paid_at) VALUES (?, ?, ?, ?, ?)",
        pay_rows,
    )

    conn.commit()
    conn.close()


def _seed_enterprise_rbac(db_path: Path) -> None:
    if db_path.exists():
        db_path.unlink()
    rng = random.Random(20261230)
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    cur.execute("PRAGMA foreign_keys = OFF;")

    cur.executescript(
        """
        CREATE TABLE departments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dept_code TEXT NOT NULL,
            dept_name TEXT NOT NULL,
            budget_amount REAL NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE roles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role_code TEXT NOT NULL,
            role_name TEXT NOT NULL,
            permission_level INTEGER NOT NULL
        );

        CREATE TABLE employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_no TEXT NOT NULL,
            full_name TEXT NOT NULL,
            email TEXT,
            phone TEXT,
            dept_id INTEGER NOT NULL,
            role_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            hired_at TEXT NOT NULL,
            FOREIGN KEY (dept_id) REFERENCES departments(id),
            FOREIGN KEY (role_id) REFERENCES roles(id)
        );

        CREATE TABLE approval_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            req_no TEXT NOT NULL,
            applicant_id INTEGER NOT NULL,
            category TEXT NOT NULL,
            amount REAL NOT NULL,
            status TEXT NOT NULL,
            reviewer_id INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY (applicant_id) REFERENCES employees(id),
            FOREIGN KEY (reviewer_id) REFERENCES employees(id)
        );

        CREATE TABLE audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            action_name TEXT NOT NULL,
            target_module TEXT NOT NULL,
            result_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(id)
        );

        CREATE INDEX idx_employees_dept ON employees(dept_id);
        CREATE INDEX idx_approvals_status ON approval_requests(status);
        """
    )

    depts = [
        ("D-RD", "研发中心", 3500000.0, "2024-01-01 09:00:00"),
        ("D-QA", "质量保障部", 1200000.0, "2024-01-01 09:00:00"),
        ("D-PM", "产品规划部", 1500000.0, "2024-01-01 09:00:00"),
        ("D-OPS", "运维安全部", 1800000.0, "2024-01-01 09:00:00"),
        ("D-FIN", "财务采购部", 900000.0, "2024-01-01 09:00:00"),
    ]
    cur.executemany(
        "INSERT INTO departments(dept_code, dept_name, budget_amount, created_at) VALUES (?, ?, ?, ?)",
        depts,
    )

    roles = [
        ("R_ADMIN", "系统管理员", 10),
        ("R_MANAGER", "部门负责人", 7),
        ("R_QA_LEAD", "测试负责人", 6),
        ("R_ENGINEER", "研发工程师", 4),
        ("R_VIEWER", "只读访客", 1),
    ]
    cur.executemany("INSERT INTO roles(role_code, role_name, permission_level) VALUES (?, ?, ?)", roles)

    base_dt = datetime(2025, 1, 10, 9, 0, 0)
    emp_rows = []
    for i in range(1, 31):
        hired = (base_dt + timedelta(days=i * 15)).strftime("%Y-%m-%d")
        emp_rows.append(
            (
                f"EMP{i:04d}",
                f"员工_{i:02d}",
                f"emp{i:02d}@corp-demo.example",
                f"137{i:04d}{rng.randint(1000, 9999)}",
                rng.randint(1, 5),
                rng.randint(1, 5),
                "active" if i % 8 != 0 else "resigned",
                hired,
            )
        )
    # Planted dirty data: duplicate emp_no, NULL email, orphan dept_id
    emp_rows.append(("EMP0003", "重复工号员工", "dup@corp-demo.example", "13700008888", 2, 4, "active", "2026-06-01"))
    emp_rows.append(("EMP0099", "缺邮箱测试员", None, None, 99, 3, "active", "2026-07-01"))
    cur.executemany(
        "INSERT INTO employees(emp_no, full_name, email, phone, dept_id, role_id, status, hired_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        emp_rows,
    )

    req_cats = ["云资源采购", "测试设备申购", "差旅报销", "软件许可续费"]
    req_statuses = ["pending", "approved", "rejected", "withdrawn"]
    req_rows = []
    for i in range(1, 56):
        ts = (base_dt + timedelta(days=rng.randint(100, 620))).strftime("%Y-%m-%d %H:%M:%S")
        amt = round(rng.uniform(200.0, 28000.0), 2)
        st = rng.choice(req_statuses)
        reviewer = rng.randint(1, 10) if st in ("approved", "rejected") else None
        req_rows.append((f"APV2026{i:04d}", rng.randint(1, 30), rng.choice(req_cats), amt, st, reviewer, ts))
    # Planted dirty data: negative amount & orphan applicant_id
    req_rows.append(("APV20269901", 888, "云资源采购", -500.0, "approved", 1, "2026-12-10 10:00:00"))
    cur.executemany(
        "INSERT INTO approval_requests(req_no, applicant_id, category, amount, status, reviewer_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        req_rows,
    )

    actions = ["login", "export_report", "update_role", "approve_request", "delete_draft"]
    modules = ["auth", "approval", "rbac", "billing", "audit"]
    log_rows = []
    for i in range(1, 91):
        ts = (base_dt + timedelta(days=rng.randint(200, 680), hours=rng.randint(0, 23))).strftime("%Y-%m-%d %H:%M:%S")
        res = "success" if i % 10 != 0 else "denied"
        log_rows.append((rng.randint(1, 30), rng.choice(actions), rng.choice(modules), res, ts))
    cur.executemany(
        "INSERT INTO audit_logs(employee_id, action_name, target_module, result_status, created_at) VALUES (?, ?, ?, ?, ?)",
        log_rows,
    )

    conn.commit()
    conn.close()


def ensure_demo_db(demo_key: str, target_dir: Path) -> Path:
    """Create (or return existing) demo database file for the given key."""
    target_dir.mkdir(parents=True, exist_ok=True)
    if demo_key == "ecommerce_orders":
        out = target_dir / "ecommerce_orders.db"
        if not out.exists():
            _seed_ecommerce_orders(out)
        return out
    if demo_key == "enterprise_rbac":
        out = target_dir / "enterprise_rbac.db"
        if not out.exists():
            _seed_enterprise_rbac(out)
        return out
    raise ValueError(f"Unknown demo database key: {demo_key}")
