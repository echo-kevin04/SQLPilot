# SQLPilot · 智能数据库结构解析与测试 SQL 工作台

[![CI Tests](https://github.com/echo-kevin04/SQLPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/echo-kevin04/SQLPilot/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![SQLite Sandbox](https://img.shields.io/badge/Sandbox-SQLite%20Isolated-003B57)
![Bilingual](https://img.shields.io/badge/UI-English%20%2F%20中文-4F46E5)
![License: MIT](https://img.shields.io/badge/License-MIT-059669)

[English](README.md) · [简体中文](README_ZH.md)

---

## 项目简介

**SQLPilot** 是一款面向新手开发者与软件测试工程师的本地化数据库解析、常用 SQL 代码生成、安全沙箱执行与自动化数据质量体检工具。界面默认英文，右上角提供 `EN / 中文` 一键切换。

- **零 API Key 可用**：导入 `.db` / `.sqlite` / `.sql` / `.csv` / `.xlsx` 后，纯离线规则引擎即可完成表结构提取、字段画像、ER 图绘制、常用业务话术与 SQL 生成、沙箱执行、危险操作拦截以及全库脏数据自动化体检。
- **可选绑定 OpenAI 兼容 API Key**：解锁 **NL2SQL 自然语言查库（带沙箱报错自动纠错闭环）** 与 **AI 数据库结构/索引/测试风险诊断报告**。

## 核心架构

```mermaid
flowchart LR
    A["多源导入 (.db / .sql / .csv / .xlsx / 内置演示库)"] --> B["SQL 方言清洗与类型推断"]
    B --> C["隔离 SQLite 沙箱副本 (可一键重置)"]
    C --> D["Schema 解析 + 字段画像 + 语义标注"]
    D --> E["ER 关系图 (声明外键 + 字段推断)"]
    D --> F["离线 SQL 生成器 (5 大分类)"]
    F --> G["QA 数据完整性体检 (孤儿FK/重复键/空值/负边界)"]
    C --> H["安全护栏 + EXPLAIN QUERY PLAN 执行器"]
    D --> I["可选 AI 引擎 (NL2SQL 沙箱自纠 + 深度诊断)"]
```

## 界面预览

| 常用话术与 SQL 工作台 | 全库测试质量体检 (QA Audit) |
| :---: | :---: |
| ![SQLPilot 主界面](docs/screenshots/sqlpilot_main.png) | ![SQLPilot 数据质量体检](docs/screenshots/sqlpilot_audit.png) |

## 快速启动

```bash
pip install -r requirements.txt
python server.py --port 8780
```

Windows 用户也可直接双击 `start.bat`，浏览器打开 `http://127.0.0.1:8780/`。

## 自动化测试

```bash
pytest -v
```
