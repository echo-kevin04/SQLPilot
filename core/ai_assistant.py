"""Optional BYO OpenAI-compatible AI assistant (NL2SQL with sandbox self-correction & schema diagnosis)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import requests

from core.sql_executor import execute_sql


def _compact_schema_prompt(schema: Dict[str, Any]) -> str:
    lines: List[str] = []
    for t in schema.get("tables", []):
        cols_desc = []
        for c in t["columns"]:
            flags = []
            if c.get("is_pk"):
                flags.append("PK")
            if c.get("is_fk") and c.get("fk_target"):
                ft = c["fk_target"]
                flags.append(f"FK->{ft['target_table']}.{ft['target_column']}")
            if c.get("samples"):
                s_str = ",".join(repr(x) for x in c["samples"][:4])
                flags.append(f"samples=[{s_str}]")
            tag_str = f" ({'; '.join(flags)})" if flags else ""
            cols_desc.append(f"  - {c['name']} {c['type']}{tag_str}")
        lines.append(f"TABLE {t['name']} (rows={t['row_count']}):\n" + "\n".join(cols_desc))
    return "\n\n".join(lines)


def _call_chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    messages: List[Dict[str, str]],
    timeout: int = 45,
) -> str:
    if not (api_key or "").strip():
        raise ValueError("未填写 API Key。基础解析、常用 SQL、沙箱运行与全库体检均无需 API Key；如需 AI 自然语言查库，请先绑定任意 OpenAI 兼容 API Key。")
    endpoint = (base_url or "https://api.deepseek.com/v1").rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = endpoint + "/chat/completions"
    payload = {
        "model": (model or "deepseek-chat").strip(),
        "messages": messages,
        "temperature": 0.1,
    }
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"AI 接口返回错误 HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("AI 接口未返回 choices 内容。")
    return str(choices[0].get("message", {}).get("content", "")).strip()


def _extract_json_or_sql(raw_text: str) -> Dict[str, str]:
    text = raw_text.strip()
    # Try JSON block
    fence_json = re.search(r"```json\s*([\s\S]*?)```", text, re.IGNORECASE)
    candidate = fence_json.group(1).strip() if fence_json else text
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict) and parsed.get("sql"):
            return {
                "sql": str(parsed["sql"]).strip(),
                "explanation": str(parsed.get("explanation", "")).strip(),
            }
    except json.JSONDecodeError:
        pass
    # Fallback: extract ```sql ... ```
    fence_sql = re.search(r"```sql\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_sql:
        return {
            "sql": fence_sql.group(1).strip(),
            "explanation": re.sub(r"```sql[\s\S]*?```", "", text, flags=re.IGNORECASE).strip(),
        }
    return {"sql": text, "explanation": ""}


def nl2sql_with_self_correction(
    db_path: Path,
    schema: Dict[str, Any],
    question: str,
    api_key: str,
    base_url: str = "https://api.deepseek.com/v1",
    model: str = "deepseek-chat",
    max_retries: int = 2,
) -> Dict[str, Any]:
    """Generate SQLite SQL from natural language and self-correct against the sandbox."""
    if not (question or "").strip():
        raise ValueError("请输入中文查询问题。")

    schema_text = _compact_schema_prompt(schema)
    system_prompt = (
        "你是资深数据库测试工程师与 SQLite 专家。"
        "请严格依据用户提供的真实 Schema 生成可直接在 SQLite 中执行的 SQL，不要臆造不存在的表或列名。"
        "请仅返回 JSON 对象，字段包括: "
        '{"sql": "<完整 SQLite SQL>", "explanation": "<逐行白话中文解释与测试注意点>"}。'
    )
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": f"数据库真实 Schema:\n{schema_text}\n\n用户问题:\n{question.strip()}",
        },
    ]

    last_sql = ""
    last_explanation = ""
    last_exec: Dict[str, Any] = {}
    attempts: List[Dict[str, Any]] = []

    for attempt_idx in range(max_retries + 1):
        reply = _call_chat_completion(base_url, api_key, model, messages)
        extracted = _extract_json_or_sql(reply)
        last_sql = extracted["sql"]
        last_explanation = extracted["explanation"]

        exec_res = execute_sql(db_path, last_sql, allow_dangerous=False, row_limit=100)
        last_exec = exec_res
        attempts.append(
            {
                "attempt": attempt_idx + 1,
                "sql": last_sql,
                "ok": exec_res["ok"],
                "error": exec_res.get("error", ""),
            }
        )
        if exec_res["ok"]:
            return {
                "ok": True,
                "sql": last_sql,
                "explanation": last_explanation,
                "retries": attempt_idx,
                "attempts": attempts,
                "execution": exec_res,
            }
        if exec_res.get("blocked"):
            return {
                "ok": False,
                "sql": last_sql,
                "explanation": last_explanation,
                "retries": attempt_idx,
                "attempts": attempts,
                "execution": exec_res,
                "error": exec_res.get("error", "SQL 被安全护栏拦截。"),
            }
        # Feed real SQLite error back to LLM for self-correction
        messages.append({"role": "assistant", "content": reply})
        messages.append(
            {
                "role": "user",
                "content": (
                    f"刚刚的 SQL 在本地 SQLite 沙箱执行报错:\n{exec_res.get('error')}\n"
                    "请修正 SQL，并继续以 JSON 格式返回 {\"sql\": \"...\", \"explanation\": \"...\"}。"
                ),
            }
        )

    return {
        "ok": False,
        "sql": last_sql,
        "explanation": last_explanation,
        "retries": max_retries,
        "attempts": attempts,
        "execution": last_exec,
        "error": last_exec.get("error", "多次重试后 SQL 仍执行失败。"),
    }


def ai_diagnose_schema(
    schema: Dict[str, Any],
    qa_audit: Dict[str, Any],
    api_key: str,
    base_url: str = "https://api.deepseek.com/v1",
    model: str = "deepseek-chat",
) -> Dict[str, Any]:
    """Produce a structured AI database architecture, index, and QA test-data report."""
    schema_text = _compact_schema_prompt(schema)
    failed_items = [
        f"- {f['title']}: 检出 {f['issue_count']} 条异常 ({f['expected']})"
        for f in (qa_audit.get("findings") or [])
        if f.get("status") == "FAIL"
    ]
    audit_summary = (
        f"健康分: {qa_audit.get('health_score', 'N/A')}%, "
        f"通过: {qa_audit.get('passed', 0)}, 失败: {qa_audit.get('failed', 0)}\n"
        + ("\n".join(failed_items) if failed_items else "当前无失败检查项。")
    )
    messages = [
        {
            "role": "system",
            "content": "你是资深数据库架构师与测试负责人。请基于真实 Schema 与 QA 数据体检结果，输出简洁、可执行、带优先级的中文 Markdown 诊断报告（包含：1. 数据质量风险与根因；2. 索引与慢查询优化 SQL；3. 表设计规范建议；4. 测试工程师造数与回归建议）。",
        },
        {
            "role": "user",
            "content": f"Schema:\n{schema_text}\n\nQA 体检结果:\n{audit_summary}",
        },
    ]
    report = _call_chat_completion(base_url, api_key, model, messages)
    return {"ok": True, "report_markdown": report}
