# SQLPilot — Database Schema Inspector & QA SQL Workbench

[![CI Tests](https://github.com/echo-kevin04/SQLPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/echo-kevin04/SQLPilot/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![SQLite Sandbox](https://img.shields.io/badge/Sandbox-SQLite%20Isolated-003B57)
![Bilingual](https://img.shields.io/badge/UI-English%20%2F%20中文-4F46E5)
![License: MIT](https://img.shields.io/badge/License-MIT-059669)

[English](README.md) · [简体中文](README_ZH.md)

---

## Overview

**SQLPilot** is a local-first database inspection, SQL snippet generation, isolated sandbox execution, and automated QA data-integrity auditing workbench built for both beginners and software QA engineers.

- **100% functional without any API key**: Import `.db` / `.sqlite` / `.sql` (MySQL, PostgreSQL, SQLite) / `.csv` / `.xlsx` files to extract schema profiles, draw ER diagrams, generate 5 categories of executable SQL snippets with plain-language descriptions, execute safely inside an isolated sandbox with guardrails and `EXPLAIN QUERY PLAN`, and run automated QA dirty-data audits.
- **Optional BYO OpenAI-compatible API key**: Unlocks **NL2SQL with sandbox self-correction** (validates generated SQL against the real SQLite sandbox and feeds runtime SQLite errors back to the model up to 2 retries) and **AI schema/index/QA diagnosis**.
- **English-default bilingual UI**: Defaults to English with a live top-bar `EN / 中文` toggle saved in `localStorage`.

## Architecture

```mermaid
flowchart LR
    A["Multi-format Import (.db / .sql / .csv / .xlsx / Demo DBs)"] --> B["SQL Dialect Normalizer & Type Inference"]
    B --> C["Isolated SQLite Sandbox Copy (1-Click Reset)"]
    C --> D["Schema Inspector + Column Profiling + Semantic Tags"]
    D --> E["SVG ER Diagram (Declared & Inferred FKs)"]
    D --> F["Offline SQL Generator (5 Categories)"]
    F --> G["QA Data-Integrity Audit (Orphan FK / Dups / NULL / Negatives)"]
    C --> H["Safety Guardrail + EXPLAIN QUERY PLAN Executor"]
    D --> I["Optional AI Engine (NL2SQL Self-Correction + Diagnosis)"]
```

## Key Capabilities

1. **Multi-source import & SQL dialect normalization**
   - Supports `.db` / `.sqlite` / `.sqlite3` (strict SQLite magic-header verification).
   - Supports `.sql` dumps (normalizes MySQL `ENGINE`/`CHARSET`/`AUTO_INCREMENT`/`COMMENT`/`UNIQUE KEY`/`ENUM`/`LOCK TABLES` and PostgreSQL `SERIAL`/`JSONB`/`::type`/`public.` syntax).
   - Supports `.csv` (UTF-8 / GB18030 detection) and multi-sheet `.xlsx` with automatic `INTEGER`/`REAL`/`TEXT` inference.
2. **Schema profiling, semantic tagging & ER diagram**
   - Extracts tables, column types, primary keys, declared and inferred foreign keys, indexes, null rate, distinct cardinality, min/max values, and sample values.
   - Tags columns with `PK`, `FK`, `PII`, `ENUM`, money, and timestamp roles.
3. **Executable SQL library (5 categories)**
   - Basic queries, multi-table `LEFT JOIN`, `GROUP BY` & Top-N analytics, QA data-integrity checks, and safe DML/DDL/index templates.
4. **Isolated sandbox & query-plan analysis**
   - All mutations execute against an isolated copy with 1-click snapshot reset.
   - Blocks destructive SQL lacking guardrails (`DELETE`/`UPDATE` without `WHERE`, `DROP`, `TRUNCATE`, `ATTACH`), including comment-bypass attempts.
   - Runs `EXPLAIN QUERY PLAN` on `SELECT` queries to highlight full table scans (`SCAN`) versus index lookups (`USING INDEX`); exports `.csv` and `.xlsx`.
5. **Automated QA data-integrity audit**
   - Executes orphan FK checks, duplicate business-key checks, NULL/blank required-field checks, and negative money/quantity boundary checks, returning a health score and sample anomalous rows.
6. **Optional BYO AI assistant**
   - Converts natural-language questions to SQLite SQL grounded in the live schema, auto-verifies inside the sandbox, and retries up to 2 rounds on SQLite errors.

## Screenshots

| SQL Snippet & Sandbox Workbench | Automated QA Data-Integrity Audit |
| :---: | :---: |
| ![SQLPilot Workbench](docs/screenshots/sqlpilot_main.png) | ![SQLPilot QA Audit](docs/screenshots/sqlpilot_audit.png) |

## Quick Start

```bash
pip install -r requirements.txt
python server.py --port 8780
```

Open `http://127.0.0.1:8780/` (Windows users may also double-click `start.bat`).

## Automated Tests

```bash
pytest -v
```
