(function () {
  "use strict";

  const state = {
    session: null,
    schema: null,
    snippets: [],
    activeCat: "all",
    lastResult: null,
    audit: null,
    aiCfg: {
      base_url: localStorage.getItem("sqlpilot_ai_url") || "https://api.deepseek.com/v1",
      model: localStorage.getItem("sqlpilot_ai_model") || "deepseek-chat",
      api_key: localStorage.getItem("sqlpilot_ai_key") || "",
    },
  };

  const CAT_LABELS = {
    basic: "基础查询",
    join: "多表关联",
    analytics: "分组统计",
    qa_audit: "测试数据核验",
    dml_ddl: "增删改与建索引",
  };

  const TAG_BADGES = {
    primary_key: ["PK", "tag-pk"],
    foreign_key: ["FK", "tag-fk"],
    pii_contact: ["PII", "tag-pii"],
    status_enum: ["ENUM", "tag-enum"],
    money_amount: ["金额", "tag-money"],
    timestamp: ["时间", "tag-time"],
  };

  function $(id) {
    return document.getElementById(id);
  }

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toast._t);
    toast._t = setTimeout(() => { el.hidden = true; }, 2600);
  }

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json();
    if (!res.ok && data.ok === false && !data.blocked) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function switchTab(tabKey) {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabKey);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `panel-${tabKey}`);
    });
  }

  function applyLoadedData(payload) {
    state.session = payload.session;
    state.schema = payload.schema;
    state.snippets = payload.snippets || [];
    state.audit = null;
    state.lastResult = null;

    $("active-db-name").textContent = state.session.display_name;
    const sum = state.schema.summary;
    $("sidebar-stats").textContent = `${sum.table_count} 表`;
    $("kpi-tables").textContent = sum.table_count;
    $("kpi-cols").textContent = sum.column_count;
    $("kpi-rows").textContent = sum.total_rows;
    $("kpi-rels").textContent = sum.relation_count;
    $("kpi-snips").textContent = state.snippets.length;

    const notesEl = $("session-notes");
    if (state.session.notes && state.session.notes.length) {
      notesEl.hidden = false;
      notesEl.innerHTML = state.session.notes.map((n) => `<div>• ${esc(n)}</div>`).join("");
    } else {
      notesEl.hidden = true;
    }

    renderSidebar();
    renderSnippets();
    renderErDiagram();
    renderProfileTable();
    $("audit-kpis").hidden = true;
    $("audit-findings").innerHTML = `<div class="card empty-state">点击右上角「一键执行全库体检」开始检测当前数据库中的脏数据与一致性风险。</div>`;
    $("btn-export-csv").disabled = true;
    $("btn-export-xlsx").disabled = true;
  }

  function renderSidebar() {
    const kw = ($("sidebar-filter").value || "").trim().toLowerCase();
    const wrap = $("table-tree");
    const tables = (state.schema?.tables || []).filter((t) => {
      if (!kw) return true;
      if (t.name.toLowerCase().includes(kw)) return true;
      return t.columns.some((c) => c.name.toLowerCase().includes(kw));
    });

    if (!tables.length) {
      wrap.innerHTML = `<div class="muted" style="padding:8px;">无匹配表或字段</div>`;
      return;
    }

    wrap.innerHTML = tables
      .map((t) => {
        const colsHtml = t.columns
          .map((c) => {
            const badges = (c.tags || [])
              .filter((tg) => TAG_BADGES[tg])
              .slice(0, 2)
              .map((tg) => `<span class="tag-mini ${TAG_BADGES[tg][1]}">${TAG_BADGES[tg][0]}</span>`)
              .join("");
            return `<div class="tree-col" title="空值率: ${c.null_rate}% | 去重: ${c.distinct_count}">
              <span class="tree-col-name">${esc(c.name)}${badges}</span>
              <span class="tree-col-type">${esc(c.type)}</span>
            </div>`;
          })
          .join("");
        return `<div class="tree-table">
          <div class="tree-table-head" data-preview-table="${esc(t.name)}">
            <span>${esc(t.name)}</span>
            <span class="tree-rows-cnt">${t.row_count} 行</span>
          </div>
          <div class="tree-cols">${colsHtml}</div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll("[data-preview-table]").forEach((el) => {
      el.addEventListener("click", () => {
        const tn = el.dataset.previewTable;
        const sql = `SELECT *\nFROM "${tn.replace(/"/g, '""')}"\nLIMIT 50;`;
        $("sql-editor").value = sql;
        switchTab("executor");
        runSql(sql);
      });
    });
  }

  function renderSnippets() {
    const kw = ($("snippet-search").value || "").trim().toLowerCase();
    const list = state.snippets.filter((s) => {
      if (state.activeCat !== "all" && s.category !== state.activeCat) return false;
      if (!kw) return true;
      return (
        s.title.toLowerCase().includes(kw) ||
        s.prompt_phrase.toLowerCase().includes(kw) ||
        s.description.toLowerCase().includes(kw) ||
        s.sql.toLowerCase().includes(kw) ||
        (s.table || "").toLowerCase().includes(kw)
      );
    });

    const wrap = $("snippet-list");
    if (!list.length) {
      wrap.innerHTML = `<div class="card empty-state" style="grid-column:1/-1;">没有匹配的 SQL 模板。</div>`;
      return;
    }

    wrap.innerHTML = list
      .map((s) => {
        const catLabel = CAT_LABELS[s.category] || s.category;
        return `<div class="snip-card">
          <div class="snip-head">
            <div class="snip-title">${esc(s.title)}</div>
            <span class="snip-cat cat-${esc(s.category)}">${esc(catLabel)}</span>
          </div>
          <div class="snip-phrase">常用说法：${esc(s.prompt_phrase)}</div>
          <div class="snip-desc">${esc(s.description)}</div>
          <pre class="code-pre">${esc(s.sql)}</pre>
          <div class="snip-actions">
            <button class="btn btn-primary btn-sm" data-run-snip="${esc(s.id)}">一键试跑</button>
            <button class="btn btn-outline btn-sm" data-copy-snip="${esc(s.id)}">复制 SQL</button>
            <button class="btn btn-ghost btn-sm" data-edit-snip="${esc(s.id)}">填入编辑器</button>
          </div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll("[data-run-snip]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const s = state.snippets.find((x) => x.id === btn.dataset.runSnip);
        if (!s) return;
        $("sql-editor").value = s.sql;
        switchTab("executor");
        runSql(s.sql);
      });
    });
    wrap.querySelectorAll("[data-edit-snip]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const s = state.snippets.find((x) => x.id === btn.dataset.editSnip);
        if (!s) return;
        $("sql-editor").value = s.sql;
        switchTab("executor");
      });
    });
    wrap.querySelectorAll("[data-copy-snip]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const s = state.snippets.find((x) => x.id === btn.dataset.copySnip);
        if (!s) return;
        try {
          await navigator.clipboard.writeText(s.sql);
          toast("已复制 SQL 代码");
        } catch {
          toast("复制失败，请手动选中复制");
        }
      });
    });
  }

  function renderResultTable(container, columns, rows) {
    if (!columns || !columns.length) {
      container.innerHTML = `<div class="empty-state">无返回列</div>`;
      return;
    }
    if (!rows || !rows.length) {
      container.innerHTML = `<table class="data-table"><thead><tr>${columns
        .map((c) => `<th>${esc(c)}</th>`)
        .join("")}</tr></thead><tbody><tr><td colspan="${columns.length}" class="empty-state">查询成功，0 条匹配记录</td></tr></tbody></table>`;
      return;
    }
    const thead = `<thead><tr>${columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>`;
    const tbody = `<tbody>${rows
      .map(
        (r) =>
          `<tr>${r
            .map((v) =>
              v === null || v === undefined
                ? `<td class="null-cell">NULL</td>`
                : `<td>${esc(v)}</td>`
            )
            .join("")}</tr>`
      )
      .join("")}</tbody>`;
    container.innerHTML = `<table class="data-table">${thead}${tbody}</table>`;
  }

  async function runSql(sqlOverride) {
    if (!state.session) return;
    const sql = sqlOverride !== undefined ? sqlOverride : $("sql-editor").value;
    const allowDangerous = $("allow-dangerous").checked;
    const banner = $("exec-banner");
    const planBox = $("query-plan-box");
    const wrap = $("exec-table-wrap");

    banner.hidden = true;
    planBox.hidden = true;

    try {
      const res = await apiJson(`/api/session/${state.session.session_id}/execute`, {
        method: "POST",
        body: JSON.stringify({ sql, allow_dangerous: allowDangerous, row_limit: 500 }),
      });

      if (res.blocked) {
        banner.hidden = false;
        banner.className = "alert-banner blocked";
        banner.textContent = res.error.startsWith("安全护栏") ? res.error : `安全护栏拦截：${res.error}`;
        $("exec-meta").textContent = "已拦截";
        $("btn-export-csv").disabled = true;
        $("btn-export-xlsx").disabled = true;
        state.lastResult = null;
        return;
      }
      if (!res.ok) {
        banner.hidden = false;
        banner.className = "alert-banner error";
        banner.textContent = `SQL 执行错误：${res.error}`;
        $("exec-meta").textContent = `失败 (${res.elapsed_ms} ms)`;
        $("btn-export-csv").disabled = true;
        $("btn-export-xlsx").disabled = true;
        state.lastResult = null;
        return;
      }

      state.lastResult = { columns: res.columns, rows: res.rows, sql };
      $("exec-meta").textContent = `返回 ${res.row_count} 行${res.truncated ? " (已截断至前 500 行)" : ""} · 耗时 ${res.elapsed_ms} ms`;
      $("btn-export-csv").disabled = false;
      $("btn-export-xlsx").disabled = false;

      if (res.query_plan && res.query_plan.length) {
        planBox.hidden = false;
        const lines = res.query_plan.map((p) => `<div>EXPLAIN: ${esc(p)}</div>`).join("");
        const hints = (res.hints || [])
          .map((h) => `<div class="${h.startsWith("命中") ? "plan-hit" : "plan-hint"}">${esc(h)}</div>`)
          .join("");
        planBox.innerHTML = lines + hints;
      }

      renderResultTable(wrap, res.columns, res.rows);

      // Refresh schema if DDL/write modified the sandbox
      if (!res.is_read) {
        const refreshed = await apiJson(`/api/session/${state.session.session_id}/schema`);
        state.schema = refreshed.schema;
        const sum = state.schema.summary;
        $("kpi-tables").textContent = sum.table_count;
        $("kpi-cols").textContent = sum.column_count;
        $("kpi-rows").textContent = sum.total_rows;
        renderSidebar();
        renderErDiagram();
        renderProfileTable();
        banner.hidden = false;
        banner.className = "alert-banner success";
        banner.textContent = "写操作已在隔离沙箱中生效，已自动刷新表结构统计（顶部可一键重置沙箱）。";
      }
    } catch (err) {
      banner.hidden = false;
      banner.className = "alert-banner error";
      banner.textContent = `请求异常：${err.message}`;
    }
  }

  function renderErDiagram() {
    const graph = state.schema?.er_graph;
    const wrap = $("er-svg-wrap");
    if (!graph || !graph.nodes.length) {
      wrap.innerHTML = `<div class="empty-state">无表结构数据</div>`;
      return;
    }

    const nodes = graph.nodes;
    const edges = graph.edges || [];
    $("er-meta").textContent = `${nodes.length} 张表 · ${edges.length} 条关联边`;

    const colsPerRow = Math.min(3, Math.max(1, nodes.length));
    const cardW = 240;
    const gapX = 72;
    const gapY = 44;
    const headerH = 34;
    const rowH = 20;

    const positions = {};
    let maxY = 0;
    const rowHeights = [];
    const totalRows = Math.ceil(nodes.length / colsPerRow);

    for (let r = 0; r < totalRows; r++) {
      let maxH = 0;
      for (let c = 0; c < colsPerRow; c++) {
        const idx = r * colsPerRow + c;
        if (idx >= nodes.length) break;
        const h = headerH + nodes[idx].columns.length * rowH + 12;
        if (h > maxH) maxH = h;
      }
      rowHeights.push(maxH);
    }

    let curY = 24;
    for (let r = 0; r < totalRows; r++) {
      for (let c = 0; c < colsPerRow; c++) {
        const idx = r * colsPerRow + c;
        if (idx >= nodes.length) break;
        const n = nodes[idx];
        const x = 24 + c * (cardW + gapX);
        const h = headerH + n.columns.length * rowH + 12;
        positions[n.id] = { x, y: curY, w: cardW, h, node: n };
      }
      curY += rowHeights[r] + gapY;
      maxY = curY;
    }

    const svgW = 24 * 2 + colsPerRow * cardW + (colsPerRow - 1) * gapX;
    const svgH = Math.max(280, maxY);

    let edgeSvg = "";
    edges.forEach((e) => {
      const a = positions[e.from_table];
      const b = positions[e.to_table];
      if (!a || !b) return;
      const ax = a.x + a.w / 2;
      const ay = a.y + headerH / 2;
      const bx = b.x + b.w / 2;
      const by = b.y + headerH / 2;
      const dash = e.declared ? "" : `stroke-dasharray="5,4"`;
      const color = e.declared ? "#4f46e5" : "#64748b";
      const midX = (ax + bx) / 2;
      const midY = (ay + by) / 2 - 14;
      edgeSvg += `<path d="M ${ax} ${ay} Q ${midX} ${midY} ${bx} ${by}" fill="none" stroke="${color}" stroke-width="2" ${dash} marker-end="url(#er-arrow)" opacity="0.82" />`;
    });

    let nodeSvg = "";
    nodes.forEach((n) => {
      const p = positions[n.id];
      const colsLines = n.columns
        .map((c, idx) => {
          const cy = p.y + headerH + 15 + idx * rowH;
          const prefix = c.is_pk ? "[PK] " : c.is_fk ? "[FK] " : "";
          const fill = c.is_pk ? "#92400e" : c.is_fk ? "#1e40af" : "#334155";
          return `<text x="${p.x + 10}" y="${cy}" font-size="11.5" font-family="ui-monospace,Consolas,monospace" fill="${fill}">${esc(prefix + c.name)}</text>
            <text x="${p.x + p.w - 10}" y="${cy}" text-anchor="end" font-size="10.5" font-family="ui-monospace,Consolas,monospace" fill="#64748b">${esc(c.type)}</text>`;
        })
        .join("");

      nodeSvg += `<g>
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.2" />
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${headerH}" rx="8" fill="#4f46e5" />
        <rect x="${p.x}" y="${p.y + headerH - 8}" width="${p.w}" height="8" fill="#4f46e5" />
        <text x="${p.x + 11}" y="${p.y + 21}" font-size="12.5" font-weight="700" fill="#ffffff">${esc(n.id)}</text>
        <text x="${p.x + p.w - 10}" y="${p.y + 21}" text-anchor="end" font-size="10.5" fill="#e0e7ff">${n.row_count} 行</text>
        ${colsLines}
      </g>`;
    });

    wrap.innerHTML = `<svg width="${svgW}" height="${svgH}" viewBox="0 0 ${svgW} ${svgH}" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <marker id="er-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" fill="#4f46e5" />
        </marker>
      </defs>
      ${edgeSvg}
      ${nodeSvg}
    </svg>`;
  }

  function renderProfileTable() {
    const sel = $("profile-table-select");
    const current = sel.value || "__all__";
    const tables = state.schema?.tables || [];
    sel.innerHTML = `<option value="__all__">全部数据表</option>` +
      tables.map((t) => `<option value="${esc(t.name)}">${esc(t.name)} (${t.row_count}行)</option>`).join("");
    if ([...sel.options].some((o) => o.value === current)) sel.value = current;

    const filter = sel.value;
    const tbody = $("profile-table").querySelector("tbody");
    const rows = [];
    tables
      .filter((t) => filter === "__all__" || t.name === filter)
      .forEach((t) => {
        t.columns.forEach((c) => {
          const tags = (c.tags || [])
            .map((tg) => TAG_BADGES[tg] ? `<span class="tag-mini ${TAG_BADGES[tg][1]}">${TAG_BADGES[tg][0]}</span>` : "")
            .join("");
          const mm = c.min_value === null && c.max_value === null ? "-" : `${esc(c.min_value)} ~ ${esc(c.max_value)}`;
          const samp = (c.samples || []).slice(0, 3).map((x) => esc(x)).join(", ") || "-";
          rows.push(`<tr>
            <td><strong>${esc(t.name)}</strong></td>
            <td><code>${esc(c.name)}</code></td>
            <td>${esc(c.type)}</td>
            <td>${tags || "-"}</td>
            <td>${c.null_count} (${c.null_rate}%)</td>
            <td>${c.distinct_count}</td>
            <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;">${mm}</td>
            <td style="max-width:220px;overflow:hidden;text-overflow:ellipsis;">${samp}</td>
          </tr>`);
        });
      });
    tbody.innerHTML = rows.join("");
  }

  async function runAudit() {
    if (!state.session) return;
    $("btn-run-audit").disabled = true;
    $("btn-run-audit").textContent = "体检中...";
    try {
      const data = await apiJson(`/api/session/${state.session.session_id}/qa-audit`, {
        method: "POST",
        body: "{}",
      });
      const a = data.audit;
      state.audit = a;
      $("audit-kpis").hidden = false;
      $("audit-score").textContent = `${a.health_score}%`;
      $("audit-total").textContent = a.total_checks;
      $("audit-pass").textContent = a.passed;
      $("audit-fail").textContent = a.failed;

      const wrap = $("audit-findings");
      wrap.innerHTML = a.findings
        .map((f) => {
          const pillCls = f.status === "PASS" ? "pass" : "fail";
          const pillTxt = f.status === "PASS" ? "PASS · 0 异常" : f.status === "ERROR" ? "ERROR" : `FAIL · ${f.issue_count} 条异常`;
          let sampleHtml = "";
          if (f.sample_rows && f.sample_rows.length) {
            sampleHtml = `<div class="table-wrap" style="margin-top:8px;max-height:180px;">
              <table class="data-table">
                <thead><tr>${f.sample_columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
                <tbody>${f.sample_rows.map((r) => `<tr>${r.map((v) => v === null ? `<td class="null-cell">NULL</td>` : `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody>
              </table>
            </div>`;
          }
          return `<div class="audit-item ${esc(f.status)}">
            <div class="audit-item-head">
              <div>
                <strong>${esc(f.title)}</strong>
                <div class="muted">${esc(f.description)}（预期：${esc(f.expected)}）</div>
              </div>
              <div style="display:flex;gap:8px;align-items:center;">
                <span class="status-pill ${pillCls}">${pillTxt}</span>
                <button class="btn btn-outline btn-sm" data-audit-sql="${esc(f.id)}">在沙箱查看</button>
              </div>
            </div>
            ${sampleHtml}
          </div>`;
        })
        .join("");

      wrap.querySelectorAll("[data-audit-sql]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = a.findings.find((x) => x.id === btn.dataset.auditSql);
          if (!item) return;
          $("sql-editor").value = item.sql;
          switchTab("executor");
          runSql(item.sql);
        });
      });
      toast(`体检完成：${a.passed} 通过 / ${a.failed} 异常`);
    } catch (err) {
      toast(`体检失败：${err.message}`);
    } finally {
      $("btn-run-audit").disabled = false;
      $("btn-run-audit").textContent = "一键执行全库体检";
    }
  }

  async function downloadExport(fmt) {
    if (!state.session || !state.lastResult) return;
    try {
      const res = await fetch(`/api/session/${state.session.session_id}/export`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          format: fmt,
          columns: state.lastResult.columns,
          rows: state.lastResult.rows,
        }),
      });
      if (!res.ok) throw new Error(`导出失败 HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `sqlpilot_result.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast(`已导出 ${a.download}`);
    } catch (err) {
      toast(err.message);
    }
  }

  async function loadDemo(key) {
    try {
      const data = await apiJson("/api/demos/load", {
        method: "POST",
        body: JSON.stringify({ key }),
      });
      applyLoadedData(data);
      toast(`已加载演示库：${data.session.display_name}`);
    } catch (err) {
      toast(`加载失败：${err.message}`);
    }
  }

  async function handleFileUpload(file) {
    if (!file) return;
    $("import-status").textContent = `正在解析 ${file.name} ...`;
    try {
      const b64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("读取文件失败"));
        reader.readAsDataURL(file);
      });
      const data = await apiJson("/api/import", {
        method: "POST",
        body: JSON.stringify({ filename: file.name, content_base64: b64 }),
      });
      applyLoadedData(data);
      $("import-modal").hidden = true;
      $("import-status").textContent = "";
      toast(`导入成功：${file.name}`);
    } catch (err) {
      $("import-status").textContent = `导入失败：${err.message}`;
    }
  }

  function updateAiBadge() {
    const hasKey = Boolean((state.aiCfg.api_key || "").trim());
    const el = $("ai-status-badge");
    el.textContent = hasKey ? `已配置 (${state.aiCfg.model})` : "未绑定 API Key";
    el.className = `status-pill ${hasKey ? "pass" : "warn"}`;
  }

  async function runAiNl2Sql() {
    if (!state.session) return;
    const question = ($("ai-question").value || "").trim();
    if (!question) {
      toast("请先输入中文查询问题");
      return;
    }
    if (!state.aiCfg.api_key) {
      $("ai-modal").hidden = false;
      toast("请先填写 OpenAI 兼容 API Key");
      return;
    }
    $("btn-ai-nl2sql").disabled = true;
    $("btn-ai-nl2sql").textContent = "生成验证中...";
    try {
      const res = await apiJson(`/api/session/${state.session.session_id}/ai/nl2sql`, {
        method: "POST",
        body: JSON.stringify({ question, ...state.aiCfg }),
      });
      $("ai-output-card").hidden = false;
      $("ai-output-title").textContent = res.ok ? "NL2SQL 生成并通过沙箱验证" : "NL2SQL 执行未通过";
      $("ai-retry-meta").textContent = `自动纠错重试次数：${res.retries ?? 0}`;
      const body = $("ai-output-body");
      body.innerHTML = `
        <pre class="code-pre">${esc(res.sql || "")}</pre>
        ${res.explanation ? `<div class="md-box" style="margin-top:10px;">${esc(res.explanation)}</div>` : ""}
        ${res.error ? `<div class="alert-banner error" style="margin-top:10px;">${esc(res.error)}</div>` : ""}
        <div id="ai-res-table" class="table-wrap" style="margin-top:10px;"></div>
      `;
      if (res.execution && res.execution.columns && res.execution.columns.length) {
        renderResultTable($("ai-res-table"), res.execution.columns, res.execution.rows);
      } else {
        $("ai-res-table").hidden = true;
      }
    } catch (err) {
      toast(`AI 调用失败：${err.message}`);
    } finally {
      $("btn-ai-nl2sql").disabled = false;
      $("btn-ai-nl2sql").textContent = "生成并沙箱验证";
    }
  }

  async function runAiDiagnose() {
    if (!state.session) return;
    if (!state.aiCfg.api_key) {
      $("ai-modal").hidden = false;
      toast("请先填写 OpenAI 兼容 API Key");
      return;
    }
    $("btn-ai-diagnose").disabled = true;
    $("btn-ai-diagnose").textContent = "诊断中...";
    try {
      const res = await apiJson(`/api/session/${state.session.session_id}/ai/diagnose`, {
        method: "POST",
        body: JSON.stringify(state.aiCfg),
      });
      $("ai-output-card").hidden = false;
      $("ai-output-title").textContent = "AI 数据库结构与测试风险诊断报告";
      $("ai-retry-meta").textContent = `模型：${state.aiCfg.model}`;
      $("ai-output-body").innerHTML = `<div class="md-box">${esc(res.report_markdown || "")}</div>`;
    } catch (err) {
      toast(`AI 诊断失败：${err.message}`);
    } finally {
      $("btn-ai-diagnose").disabled = false;
      $("btn-ai-diagnose").textContent = "AI 表结构体检报告";
    }
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });
    $("demo-select").addEventListener("change", (e) => loadDemo(e.target.value));
    $("sidebar-filter").addEventListener("input", renderSidebar);
    $("snippet-search").addEventListener("input", renderSnippets);
    $("profile-table-select").addEventListener("change", renderProfileTable);

    $("snippet-cats").querySelectorAll(".chip").forEach((c) => {
      c.addEventListener("click", () => {
        $("snippet-cats").querySelectorAll(".chip").forEach((x) => x.classList.remove("active"));
        c.classList.add("active");
        state.activeCat = c.dataset.cat;
        renderSnippets();
      });
    });

    $("btn-run-sql").addEventListener("click", () => runSql());
    $("btn-clear-sql").addEventListener("click", () => { $("sql-editor").value = ""; });
    $("btn-export-csv").addEventListener("click", () => downloadExport("csv"));
    $("btn-export-xlsx").addEventListener("click", () => downloadExport("xlsx"));
    $("btn-run-audit").addEventListener("click", runAudit);

    $("btn-reset-sandbox").addEventListener("click", async () => {
      if (!state.session) return;
      try {
        const data = await apiJson(`/api/session/${state.session.session_id}/reset`, { method: "POST", body: "{}" });
        applyLoadedData(data);
        toast("沙箱已重置为初始导入快照");
      } catch (err) {
        toast(`重置失败：${err.message}`);
      }
    });

    // Import modal
    $("btn-open-import").addEventListener("click", () => { $("import-modal").hidden = false; });
    $("btn-close-import").addEventListener("click", () => { $("import-modal").hidden = true; });
    $("btn-pick-file").addEventListener("click", () => $("file-input").click());
    $("file-input").addEventListener("change", (e) => handleFileUpload(e.target.files[0]));
    const dz = $("dropzone");
    dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      handleFileUpload(e.dataTransfer.files[0]);
    });

    // AI modal
    $("btn-open-ai-cfg").addEventListener("click", () => {
      $("ai-base-url").value = state.aiCfg.base_url;
      $("ai-model").value = state.aiCfg.model;
      $("ai-api-key").value = state.aiCfg.api_key;
      $("ai-modal").hidden = false;
    });
    $("btn-close-ai").addEventListener("click", () => { $("ai-modal").hidden = true; });
    $("btn-save-ai").addEventListener("click", () => {
      state.aiCfg.base_url = $("ai-base-url").value.trim() || "https://api.deepseek.com/v1";
      state.aiCfg.model = $("ai-model").value.trim() || "deepseek-chat";
      state.aiCfg.api_key = $("ai-api-key").value.trim();
      localStorage.setItem("sqlpilot_ai_url", state.aiCfg.base_url);
      localStorage.setItem("sqlpilot_ai_model", state.aiCfg.model);
      localStorage.setItem("sqlpilot_ai_key", state.aiCfg.api_key);
      updateAiBadge();
      $("ai-modal").hidden = true;
      toast("AI 配置已保存（仅保存在当前浏览器）");
    });
    $("btn-clear-ai").addEventListener("click", () => {
      state.aiCfg.api_key = "";
      localStorage.removeItem("sqlpilot_ai_key");
      $("ai-api-key").value = "";
      updateAiBadge();
      toast("已清除 API Key");
    });

    $("btn-ai-nl2sql").addEventListener("click", runAiNl2Sql);
    $("btn-ai-diagnose").addEventListener("click", runAiDiagnose);
    document.querySelectorAll(".quick-prompts .chip").forEach((c) => {
      c.addEventListener("click", () => { $("ai-question").value = c.dataset.q; });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    updateAiBadge();
    loadDemo("ecommerce_orders");
  });
})();
