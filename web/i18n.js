(function () {
  "use strict";

  const KEY = "sqlpilot_lang";
  let lang = localStorage.getItem(KEY) === "zh" ? "zh" : "en";

  const ZH_TO_EN = [
    ["SQLPilot · 智能数据库解析与测试 SQL 工作台", "SQLPilot · Database Schema Inspector & QA SQL Workbench"],
    ["数据库结构解析 · 常用话术与 SQL 生成 · 安全沙箱 · QA 质量体检", "Schema Inspector · SQL Generator · Safe Sandbox · QA Integrity Audit"],
    ["未加载数据库", "No database loaded"],
    ["切换演示数据库", "Switch demo database"],
    ["演示库：电商交易订单库", "Demo: E-Commerce Orders"],
    ["演示库：企业权限审批库", "Demo: Enterprise RBAC"],
    ["导入数据库", "Import DB"],
    ["重置沙箱", "Reset Sandbox"],
    ["AI 设置", "AI Settings"],
    ["数据表结构浏览器", "Schema Explorer"],
    ["筛选表名或字段名...", "Filter tables or columns..."],
    ["数据表数量", "Tables"],
    ["字段总数", "Columns"],
    ["累计数据行", "Total Rows"],
    ["表间关联关系", "Relations"],
    ["生成 SQL 模板", "SQL Templates"],
    ["常用话术与 SQL 库", "SQL Templates"],
    ["SQL 沙箱执行器", "SQL Sandbox"],
    ["ER 表关系与字段画像", "ER Graph & Profiling"],
    ["全库测试质量体检 (QA)", "QA Integrity Audit"],
    ["AI 自然语言查库与诊断", "AI NL2SQL & Diagnosis"],
    ["全部数据表", "All Tables"],
    ["全部", "All"],
    ["基础查询", "Basic"],
    ["多表关联", "JOIN"],
    ["分组统计", "Analytics"],
    ["测试数据核验", "QA Audit"],
    ["增删改与建索引", "DML / DDL"],
    ["搜索场景、表名、SQL 关键字...", "Search scenarios, tables, or SQL..."],
    ["SQL 沙箱执行器（所有修改仅作用于隔离副本，可一键重置）", "SQL Sandbox (changes apply to an isolated copy; 1-click reset)"],
    ["允许高危语句 (DROP / 无 WHERE 批改删)", "Allow destructive SQL (DROP / UPDATE/DELETE without WHERE)"],
    ["在此输入 SQLite SQL 语句，或从「常用话术与 SQL 库」点击「一键试跑」...", "Enter SQLite SQL here, or click Run on any template card..."],
    ["运行 SQL", "Run SQL"],
    ["清空", "Clear"],
    ["导出 CSV", "Export CSV"],
    ["导出 Excel (.xlsx)", "Export Excel (.xlsx)"],
    ["执行结果", "Results"],
    ["等待执行", "Idle"],
    ["输入 SQL 或点击左侧任意数据表即可预览查询结果。", "Run a query or click any table on the left to preview rows."],
    ["ER 实体关系图（实线：已声明外键 / 虚线：字段名推断关联）", "ER Diagram (Solid: declared FK / Dashed: inferred FK)"],
    ["全库字段质量画像", "Column Profiling"],
    ["表名", "Table"],
    ["字段名", "Column"],
    ["类型", "Type"],
    ["语义标签", "Tags"],
    ["空值数 / 空值率", "Nulls / Rate"],
    ["去重基数", "Distinct"],
    ["最小 / 最大值", "Min / Max"],
    ["样本值", "Samples"],
    ["测试工程师自动化数据质量体检（离线规则引擎）", "Automated QA Data-Integrity Audit (Offline Engine)"],
    ["自动执行全部孤儿外键、业务唯一键重复、必填/联系字段空值、金额与数量负数越界检测。", "Checks orphan foreign keys, duplicate keys, NULL/blank required fields, and negative boundaries."],
    ["一键执行全库体检", "Run Full QA Audit"],
    ["数据健康分", "Health Score"],
    ["检查规则总数", "Total Checks"],
    ["通过 (PASS)", "Passed (PASS)"],
    ["异常 (FAIL)", "Failed (FAIL)"],
    ["点击右上角「一键执行全库体检」开始检测当前数据库中的脏数据与一致性风险。", "Click 'Run Full QA Audit' to scan for dirty data and integrity issues."],
    ["AI 自然语言查库 (NL2SQL + 沙箱报错自动纠错)", "AI NL2SQL (with Sandbox Error Self-Correction)"],
    ["基础解析、SQL 模板、沙箱运行与 QA 体检均无需 API Key。绑定任意 OpenAI 兼容 API Key 后，自动注入真实 Schema 生成 SQL 并在本地沙箱校验自纠（最多 2 轮）。", "Offline features require zero API key. Bind any OpenAI-compatible key to unlock schema-grounded NL2SQL with up to 2 sandbox self-correction retries."],
    ["未绑定 API Key", "No API Key"],
    ["生成并沙箱验证", "Generate & Verify"],
    ["AI 表结构体检报告", "AI Schema Diagnosis"],
    ["消费 Top 10 用户", "Top 10 Spenders"],
    ["查孤儿脏数据", "Find Orphan Rows"],
    ["状态汇总统计", "Status Summary"],
    ["导入数据库文件（自动创建隔离沙箱副本）", "Import Database (Creates Isolated Sandbox Copy)"],
    ["拖拽文件至此，或点击选择本地文件", "Drag & drop file here, or browse locally"],
    ["选择文件", "Choose File"],
    ["AI 接口配置（选填，仅保存在当前浏览器内存/LocalStorage）", "AI Provider Settings (Optional, stored in browser only)"],
    ["清除 Key", "Clear Key"],
    ["保存配置", "Save"],
    ["常用说法：", "Prompt: "],
    ["一键试跑", "Run"],
    ["复制 SQL", "Copy SQL"],
    ["填入编辑器", "Load in Editor"],
    ["在沙箱查看", "Inspect SQL"],
    ["体检中...", "Running..."],
    ["返回 ", "Rows: "],
    [" 行", ""],
    [" 表", " tables"],
    ["已拦截", "Blocked"],
    ["执行成功（沙箱内已生效，可随时重置）", "Success (applied in sandbox copy)"],
    ["金额", "MONEY"],
    ["时间", "TIME"],
  ].sort((a, b) => b[0].length - a[0].length);

  const origText = new WeakMap();
  const origPh = new WeakMap();
  let busy = false;

  function toEn(s) {
    let out = s;
    for (let i = 0; i < ZH_TO_EN.length; i++) {
      const [zh, en] = ZH_TO_EN[i];
      if (out.includes(zh)) out = out.split(zh).join(en);
    }
    return out;
  }

  function apply(root) {
    if (!root || busy) return;
    busy = true;
    try {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
      let node;
      while ((node = walker.nextNode())) {
        const p = node.parentElement;
        if (!p || p.id === "sqlpilot-lang-btn") continue;
        const tag = p.tagName;
        if (tag === "SCRIPT" || tag === "STYLE" || tag === "PRE" || tag === "CODE" || tag === "TEXTAREA") continue;
        const cur = node.nodeValue;
        if (!cur || !cur.trim()) continue;
        if (!origText.has(node)) origText.set(node, cur);
        const base = origText.get(node);
        const next = lang === "en" ? toEn(base) : base;
        if (next !== cur) node.nodeValue = next;
      }
      document.querySelectorAll("input[placeholder], textarea[placeholder]").forEach((inp) => {
        const cur = inp.getAttribute("placeholder") || "";
        if (!origPh.has(inp)) origPh.set(inp, cur);
        const base = origPh.get(inp);
        const next = lang === "en" ? toEn(base) : base;
        if (next !== cur) inp.setAttribute("placeholder", next);
      });
      document.title = lang === "en"
        ? "SQLPilot · Database Schema Inspector & QA SQL Workbench"
        : "SQLPilot · 智能数据库解析与测试 SQL 工作台";
      document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
      const btn = document.getElementById("sqlpilot-lang-btn");
      if (btn) btn.textContent = lang === "en" ? "中文" : "EN";
    } finally {
      busy = false;
    }
  }

  function mountToggle() {
    const actions = document.querySelector(".topbar-actions");
    if (!actions || document.getElementById("sqlpilot-lang-btn")) return;
    const btn = document.createElement("button");
    btn.id = "sqlpilot-lang-btn";
    btn.type = "button";
    btn.className = "btn btn-ghost";
    btn.textContent = lang === "en" ? "中文" : "EN";
    btn.addEventListener("click", () => {
      lang = lang === "en" ? "zh" : "en";
      localStorage.setItem(KEY, lang);
      apply(document.body);
    });
    actions.appendChild(btn);
  }

  document.addEventListener("DOMContentLoaded", () => {
    mountToggle();
    apply(document.body);
    let t = null;
    new MutationObserver(() => {
      if (busy) return;
      clearTimeout(t);
      t = setTimeout(() => apply(document.body), 40);
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  });
})();
