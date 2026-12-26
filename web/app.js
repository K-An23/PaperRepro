window.addEventListener("unhandledrejection", e => toast(e.reason.message || String(e.reason)));
const state = {
  tasks: [],
  taxonomy: [],
  selectedTaskId: null,
  checkedTaskIds: new Set(),
  activeCodeTab: "steps",
};

const SSH_STORAGE_KEY = "paper_repro_default_ssh";

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2600);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(Array.isArray(err.detail) ? err.detail.map(x=>x.loc.slice(1).join(".")+" · "+x.msg).join(" / ") : err.detail || res.statusText);
  }
  return res.json();
}

function getSavedSSH() {
  try {
    return JSON.parse(localStorage.getItem(SSH_STORAGE_KEY) || "null");
  } catch {
    return null;
  }
}

function loadSSHForm() {
  const cfg = getSavedSSH();
  if (!cfg) return;
  document.getElementById("ssh-host").value = cfg.host || "";
  document.getElementById("ssh-port").value = cfg.port ?? "";
  document.getElementById("ssh-user").value = cfg.user ?? "";
  document.getElementById("ssh-key").value = cfg.key_path || "";
  document.getElementById("ssh-workdir").value = cfg.remote_workdir || "~/paper_repro_runs";
  document.getElementById("ssh-conda").value = cfg.conda_env || "";
}

function readSSHForm() {
  return {
    host: document.getElementById("ssh-host").value.trim(),
    port: Number(document.getElementById("ssh-port").value) || null,
    user: document.getElementById("ssh-user").value.trim(),
    key_path: document.getElementById("ssh-key").value.trim(),
    remote_workdir: document.getElementById("ssh-workdir").value.trim() || "~/paper_repro_runs",
    conda_env: document.getElementById("ssh-conda").value.trim(),
  };
}

function verdictLabel(v) {
  return {
    surpassed: "超越论文",
    matched: "持平论文",
    below: "不如论文",
    inconclusive: "待评估",
  }[v] || v;
}

function valueLabel(v) {
  return {
    valuable: "有价值",
    conditional: "有条件价值",
    not_valuable: "当前证据不支持",
  }[v] || v;
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function stageNote(stage) {
  return {
    planning: "待探查算力或配置实验复现脚本",
    awaiting_adaptation_approval: "显存/资源需确认适配方案后继续",
    running_main: "正在执行主实验验证…",
    running_ablation: "正在执行消融归因实验…",
    running_diagnostic: "正在执行补充诊断对照…",
    completed: "实验运行已完成，可汇总指标生成价值评判",
    failed: "实验运行中断，请查看下方错误详情",
    cancelled: "实验清单已停止，已保留历史观测记录",
  }[stage] || `阶段：${stage}`;
}

function toneForAssessment(a, valueDecision) {
  const v = valueDecision || a?.value_decision;
  const c = a?.comparison_verdict;
  if (v === "valuable" || c === "surpassed") return "tone-ok";
  if (v === "not_valuable" || c === "below") return "tone-danger";
  if (v === "conditional" || c === "matched") return "tone-warn";
  return "";
}

function truncateText(s, maxLen) {
  const str = String(s ?? "");
  return str.length > maxLen ? str.slice(0, maxLen - 1) + "…" : str;
}

function renderMetricsSVG(metrics) {
  const rows = metrics.filter((m) => m.repro_mean !== null && m.repro_mean !== undefined);
  if (!rows.length) return "";
  const maxVal = Math.max(
    ...rows.flatMap((m) => [m.paper_value || 0, m.repro_mean || 0]),
    1
  );
  const rowH = 54;
  const width = 650;
  const height = rows.length * rowH + 38;
  const barX = 240;
  const barMaxW = 270;

  let bars = "";
  rows.forEach((m, i) => {
    const y = 30 + i * rowH;
    const pw = m.paper_value != null ? Math.max(5, (m.paper_value / maxVal) * barMaxW) : 0;
    const rw = Math.max(5, (m.repro_mean / maxVal) * barMaxW);
    const rColor = m.status === "surpassed" ? "#1b9650" : m.status === "below" ? "#d93829" : "#0071e3";
    const fullLabel = `${m.experiment_type === "main" ? "[主]" : "[消]"} ${m.variant_name}`;
    const label = truncateText(fullLabel, 30);

    bars += `
      <g>
        <title>${esc(fullLabel)} (${esc(m.metric_name)})</title>
        <text x="6" y="${y + 13}" font-size="12" fill="#1d1d1f" font-weight="600">${esc(label)}</text>
        <text x="6" y="${y + 29}" font-size="11" fill="#68686d">${esc(m.metric_name)}</text>
        <rect x="${barX}" y="${y + 2}" width="${barMaxW}" height="11.5" rx="5.75" fill="rgba(118,118,128,0.08)" />
        <rect x="${barX}" y="${y + 2}" width="${pw}" height="11.5" rx="5.75" fill="#c7ced8" />
        <text x="${barX + pw + 8}" y="${y + 12}" font-size="11" fill="#515156">论文 ${m.paper_value ?? "-"}</text>
        <rect x="${barX}" y="${y + 18}" width="${barMaxW}" height="12.5" rx="6.25" fill="rgba(118,118,128,0.08)" />
        <rect x="${barX}" y="${y + 18}" width="${rw}" height="12.5" rx="6.25" fill="${rColor}" />
        <text x="${barX + rw + 8}" y="${y + 29}" font-size="11" fill="#1d1d1f" font-weight="600">复现 ${m.repro_mean} ${m.delta_pct != null ? `(${m.delta_pct > 0 ? "+" : ""}${m.delta_pct}%)` : ""}</text>
      </g>
    `;
  });

  return `
    <div class="chart-wrap">
      <svg width="100%" viewBox="0 0 ${width} ${height}" style="font-family:var(--font-sans);" xmlns="http://www.w3.org/2000/svg">
        <rect x="${barX}" y="6" width="14" height="8" rx="4" fill="#c7ced8" />
        <text x="${barX + 19}" y="14" font-size="11.5" fill="#68686d">论文报告值</text>
        <rect x="${barX + 96}" y="6" width="14" height="8" rx="4" fill="#0071e3" />
        <text x="${barX + 115}" y="14" font-size="11.5" fill="#68686d">Agent 复现实测均值</text>
        ${bars}
      </svg>
    </div>
  `;
}

function updateKPIs() {
  const tasks = state.tasks;
  document.getElementById("kpi-total").textContent = tasks.length;
  document.getElementById("kpi-matched").textContent = tasks.filter(
    (t) => t.assessment_version === 2 && t.assessment && ["surpassed", "matched"].includes(t.assessment.comparison_verdict)
  ).length;
  document.getElementById("kpi-valuable").textContent = tasks.filter(
    (t) => !t.in_kb && t.assessment_version === 2 && t.assessment && t.assessment.recommended_for_kb
  ).length;
  const inkb = tasks.filter((t) => t.in_kb).length;
  document.getElementById("kpi-inkb").textContent = inkb;
}

function renderTaskList() {
  const container = document.getElementById("task-list");
  if (!state.tasks.length) {
    container.innerHTML = `<div class="empty-state">
      <span class="empty-orb"><svg class="ico" style="width:22px;height:22px;" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg></span>
      <strong style="color:var(--text);">暂无复现任务</strong>
      <span>点击右上角「新建论文复现」或「载入示例」开始。</span>
    </div>`;
    return;
  }

  container.innerHTML = state.tasks
    .map((t) => {
      const a = t.assessment_version === 2 ? t.assessment : null;
      const canCheck = a && t.stage === "completed";
      const checked = state.checkedTaskIds.has(t.task_id) ? "checked" : "";
      const selected = state.selectedTaskId === t.task_id ? "selected" : "";
      const oneLine = a ? a.one_line_summary : stageNote(t.stage);
      const tone = toneForAssessment(a);
      return `
        <div class="task-card ${selected}" data-id="${esc(t.task_id)}">
          <div class="task-card-top">
            <input type="checkbox" class="task-chk" ${canCheck ? "" : 'disabled title="完成复现并生成价值评估后可勾选归档"'} data-id="${esc(t.task_id)}" ${checked} />
            <div class="task-title">${esc(t.title)}</div>
          </div>
          <div class="one-line ${tone}">${esc(oneLine)}</div>
          <div class="badge-row">
            ${a ? `<span class="badge b-${a.comparison_verdict}">${verdictLabel(a.comparison_verdict)}</span>` : `<span class="badge b-neutral">${esc(t.stage)}</span>`}
            ${a ? `<span class="badge b-${a.value_decision}">${valueLabel(a.value_decision)}</span>` : ""}
            ${t.in_kb ? '<span class="badge b-inkb">✓ 已入知识库</span>' : ""}
            ${(t.suggested_categories || []).slice(0, 2).map((c) => `<span class="badge b-cat">${esc(c)}</span>`).join("")}
          </div>
        </div>
      `;
    })
    .join("");

  container.querySelectorAll(".task-card").forEach((card) => {
    card.addEventListener("click", (e) => {
      if (e.target.classList.contains("task-chk")) return;
      state.selectedTaskId = card.dataset.id;
      renderTaskList();
      renderDetail();
    });
  });

  container.querySelectorAll(".task-chk").forEach((chk) => {
    chk.addEventListener("change", () => {
      if (chk.checked) state.checkedTaskIds.add(chk.dataset.id);
      else state.checkedTaskIds.delete(chk.dataset.id);
      syncBatchButton();
    });
  });
  syncBatchButton();
}

function syncBatchButton() {
  const n = state.checkedTaskIds.size;
  document.getElementById("selected-count").textContent = n;
  document.getElementById("btn-batch-kb").disabled = n === 0;
}

function renderDetail() {
  const panel = document.getElementById("detail-panel");
  const t = state.tasks.find((x) => x.task_id === state.selectedTaskId);
  if (!t) {
    panel.innerHTML = `<div class="empty-state detail-empty">
      <span class="empty-orb"><svg class="ico" style="width:22px;height:22px;" viewBox="0 0 24 24"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg></span>
      <strong style="color:var(--text);">选择一篇论文查看复现详情</strong>
      <span>左侧点击任意任务可查看指标对比图表、消融归因审计、价值评判与实验重放资产。</span>
    </div>`;
    return;
  }

  const a = t.assessment_version === 2 ? t.assessment : null;
  const audit = t.ablation_audit;
  const adapt = t.adaptation;
  const rp = t.resource_profile;

  const codeContent =
    state.activeCodeTab === "steps"
      ? t.artifact?.repro_steps_md || "复现完成后自动生成实验重放步骤。"
      : state.activeCodeTab === "dockerfile"
      ? t.artifact?.dockerfile || "复现完成后自动生成 Dockerfile。"
      : state.activeCodeTab === "yaml"
      ? t.artifact?.reproducibility_yaml || "复现完成后自动生成 reproducibility.yaml。"
      : (t.logs || []).join("\n") || "暂无运行日志。";

  panel.innerHTML = `
    <div class="detail-section">
      <div class="panel-header" style="margin-bottom:8px;">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h2 style="margin:0;font-size:17.5px;">${esc(t.title)}</h2>
            ${t.in_kb ? '<span class="badge b-inkb">✓ 已归档入库</span>' : ""}
          </div>
          <p class="muted">Task ID: <code>${esc(t.task_id)}</code> · 声明的源码来源（未核验）: <code>${esc(t.artifact?.source_basis || "-")}</code> · 目标: <code>${esc(t.execution_target)}</code></p>
        </div>
        <div class="toolbar">
          <button class="btn btn-sm btn-ghost" id="btn-reprobe">重新探查算力</button>
          ${t.in_kb ? "" : '<button class="btn btn-sm btn-primary" id="btn-ingest-one">确认归档</button>'}
          <button class="btn btn-sm btn-danger" id="btn-delete-task">删除</button>
        </div>
      </div>
      <p style="font-size:13px;color:#334155;margin:6px 0 10px;"><strong>任务概述：</strong>${esc(t.task_overview || "未填写")}</p>
      <div class="badge-row">
        ${(t.suggested_categories || []).map((c) => `<span class="badge b-cat">${esc(c)}</span>`).join("")}
      </div>
    </div>

    ${adapt && adapt.needed && adapt.approved === null ? `
      <div class="detail-section">
        <div class="alert-box alert-warn">
          <strong>资源不足，需确认适配方案：</strong>${esc(adapt.reason)}<br/>
          <strong>预计资源与耗时：</strong>${adapt.estimated_vram_gb} GB 显存 · 约 ${adapt.estimated_minutes} 分钟<br/>
          <strong>结论影响分析：</strong>${esc(adapt.conclusion_impact_analysis)}
          <pre class="code-box" style="margin-top:8px;max-height:140px;">${esc(JSON.stringify(adapt.adapted_setting, null, 2))}</pre>
          <div class="toolbar" style="margin-top:10px;">
            <button class="btn btn-sm btn-success" id="btn-approve-adapt">同意适配方案并继续</button>
            <button class="btn btn-sm btn-danger" id="btn-reject-adapt">拒绝并暂停</button>
          </div>
        </div>
      </div>
    ` : ""}

    ${a ? `
      <div class="detail-section">
        <h3>复现结论与严格价值判断</h3>
        <div class="alert-box ${a.value_decision === "valuable" ? "alert-ok" : a.value_decision === "conditional" ? "alert-warn" : "alert-danger"}">
          <div style="font-size:14px;font-weight:600;margin-bottom:4px;">一句话概括：${esc(a.one_line_summary)}</div>
          <div><strong>价值判定：</strong>${valueLabel(a.value_decision)}（解决提出的问题：${a.solves_claimed_problem == null ? "证据不足" : a.solves_claimed_problem ? "是" : "否"}）</div>
          <p style="margin:6px 0;">${a.recommended_for_kb ? "用户确认归档后可供 RSI 微调系统自动检索使用。" : "仅供复核与归档备查，不导出到 RSI 微调系统。"}</p>
          <div style="margin-top:4px;"><strong>统计证据：</strong>${esc(a.statistical_support)}</div>
          <div style="margin-top:6px;"><strong>批判性评判：</strong>${esc(a.critical_review)}</div>
        </div>
        ${audit && audit.suspicious_discrepancy ? `
          <div class="alert-box alert-danger">
            <strong>消融-主实验归因异常警示：</strong>${esc(audit.diagnosis)}
            <ul style="margin:6px 0 0 18px;padding:0;">
              ${(audit.extra_ablations_proposed || []).map((x) => `<li>${esc(x)}</li>`).join("")}
            </ul>
          </div>
        ` : audit ? `<div class="alert-box alert-info"><strong>消融审计：</strong>${esc(audit.diagnosis)}</div>` : ""}
      </div>
    ` : ""}

    <div class="detail-section">
      <h3>主实验与消融实验指标对比</h3>
      ${renderMetricsSVG(t.metrics || [])}
      ${(t.metrics || []).length ? `
        <table class="metrics-table">
          <thead><tr><th>类型</th><th>实验变体</th><th>指标</th><th>论文值</th><th>复现均值 ± Std</th><th>差距</th><th>判定</th></tr></thead>
          <tbody>
            ${t.metrics.map((m) => `
              <tr>
                <td><code>${esc(m.experiment_type)}</code></td>
                <td style="font-weight:500;">${esc(m.variant_name)}</td>
                <td>${esc(m.metric_name)}</td>
                <td>${m.paper_value ?? "-"}</td>
                <td>${m.repro_mean != null ? `${m.repro_mean} ± ${m.repro_std ?? "—"}` : "-"}</td>
                <td>${m.delta_pct != null ? `${m.delta_pct > 0 ? "+" : ""}${m.delta_pct}%` : "-"}</td>
                <td><span class="badge b-${m.status}">${verdictLabel(m.status)}</span></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      ` : '<div class="sub-surface" style="align-items:center;text-align:center;padding:22px;"><span class="muted" style="margin:0;">暂无实验实测指标。在下方执行复现命令或实验清单后将自动绘制论文对比图与统计表。</span></div>'}
    </div>

    <div class="detail-section">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px;">
        <h3 style="margin:0;">执行实验与评估</h3>
        <button class="btn btn-sm btn-ghost" id="btn-evaluate">汇总已有指标并重新评估</button>
      </div>
      <p class="muted" style="margin-bottom:10px;">
        当前阶段 <span class="badge b-neutral">${esc(t.stage)}</span>
        · 运行目录 <span class="path-chip" title="${esc(t.ssh_config?.remote_workdir || "本地任务目录")}">${esc(t.ssh_config?.remote_workdir || "本地任务目录")}</span>
        ${t.artifact?.source_dir ? ` · 重放包 <span class="path-chip" title="${esc(t.artifact.source_dir)}">${esc(t.artifact.source_dir)}</span>` : ""}
      </p>
      ${t.error ? '<p class="alert-box alert-danger">'+esc(t.error)+'</p>' : ''}
      ${t.metrics_from_commands || t.stage === "failed" ? `
        <div class="sub-surface">
          <button class="btn btn-sm btn-ghost" id="btn-codex-review">用 Codex 分析结果</button>
          <p class="muted">发送实验设计、指标与近期日志，由 Codex 判断是否需要调整实验。</p>
          <div id="codex-review-result" role="status" style="white-space:pre-wrap;overflow-wrap:anywhere"></div>
        </div>
      ` : ""}
      ${t.pdf_path ? '<div class="sub-surface">'+
        '<h3 style="margin:0;">从论文生成代码</h3>'+
        '<p class="muted" style="margin:0;">所选 PDF 页的文字和实验目标会发送给所选模型，最多调用两次。Codex CLI 使用工作台所在电脑的登录，DeepSeek 使用 API 账户。</p>'+
        '<input class="input" id="pdf-focus" placeholder="实验目标 · 如第 4.1 节的主实验与消融，留空由模型选择" style="width:100%">'+
        '<div class="toolbar"><input class="input" id="pdf-pages" placeholder="页码如 1,5,6 · 默认全文">'+
        '<label>模型 <select class="input" id="pdf-provider"><option value="deepseek">DeepSeek</option><option value="codex">Codex CLI</option></select></label>'+
        '<button class="btn btn-sm btn-primary" id="generate-pdf">生成实验代码</button></div>'+
        '<details id="paper-assets"><summary>准备模型与数据</summary>'+
        '<p class="muted">Codex 根据论文和关联仓库确定资源。执行前会检查目标主机缓存并同步缺失文件。</p>'+
        '<div class="toolbar"><input class="input" id="asset-source-files" aria-label="官方源文件路径" placeholder="源码路径，可留空自动选择">'+
        '<input class="input" id="asset-source-revision" aria-label="源码分支或提交" placeholder="源码分支或提交 · 默认 main">'+
        '<button class="btn btn-sm btn-ghost" id="resolve-assets">解析资源版本</button>'+
        '<button class="btn btn-sm btn-ghost" id="prepare-assets">立即准备</button></div>'+
        '<div id="asset-note" role="status" style="white-space:pre-wrap;overflow-wrap:anywhere"></div></details>'+
        '<div id="draft-note" class="muted" style="white-space:pre-wrap;overflow-wrap:anywhere" role="status"></div>'+
        '<details id="draft-detail" hidden><summary>查看生成的源代码与假设</summary><pre id="draft-text" class="code-box" style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:380px;overflow:auto"></pre></details></div>' : ""}

      <div style="margin:10px 0;">
        <label style="display:flex;flex-direction:column;gap:5px;font-size:12.5px;font-weight:500;color:var(--text-secondary);">
          关联本机实验脚本（可选 · 执行 python {script} main 等命令时自动同步）
          <input id="exec-script" class="input" placeholder="如 D:/experiments/repro_dora.py（适配设置由脚本读取 PAPER_REPRO_SETTINGS）" style="width:100%"/>
        </label>
      </div>

      <details style="margin:12px 0" id="campaign-panel" ${t.campaign ? "open":""}>
        <summary>自主实验清单 · 按计划运行主实验、消融与条件诊断</summary>
        <p class="muted">填入上方脚本路径后，可从脚本声明读取清单或在下方粘贴 JSON。仅当主实验达标且消融证据不足时追加诊断对照。</p>
        <textarea class="input" id="experiment-plan" rows="4" style="width:100%;font-family:var(--font-mono);" placeholder="留空则自动读取脚本中的 # PAPER_REPRO_PLAN:"></textarea>
        <div class="toolbar">
          <button class="btn btn-sm btn-ghost" id="preview-plan">预览实验与预算</button>
          <button class="btn btn-sm btn-primary" id="run-plan" disabled>批准清单并运行</button>
          <button class="btn btn-sm btn-danger" id="stop-plan" style="display:none">本项结束后停止</button>
        </div>
        <pre id="plan-review" class="code-box" style="display:none;white-space:pre-wrap;overflow-wrap:anywhere"></pre>
        <div id="plan-progress" class="muted" role="status"></div>
      </details>

      <div class="exec-bar">
        <select id="exec-stage" class="input" title="选择本次执行所属实验阶段">
          <option value="running_main">主实验阶段</option>
          <option value="running_ablation">消融实验阶段</option>
          <option value="running_diagnostic">补充诊断阶段</option>
        </select>
        <input id="exec-cmd-input" class="input" placeholder="单条命令执行，如 python run_repro.py --seed 42（输出 PAPER_REPRO_METRIC: {...} 自动解析）" />
        <button class="btn btn-sm btn-primary" id="btn-run-cmd">执行命令</button>
      </div>
      ${rp ? `<p class="muted" style="margin-top:8px;">已探查硬件：<code>${esc(rp.target)} (${esc(rp.hostname)})</code> · GPU: ${rp.gpus?.length ? rp.gpus.map((g) => `<strong>${esc(g.name)}</strong> ${(g.memory_free_mb / 1024).toFixed(1)} GB 空闲`).join("，") : "未检测到独立 GPU（CPU 模式）"}</p>` : ""}
    </div>

    <div class="detail-section">
      <h3>实验重放资产与运行日志</h3>
      <div class="code-tabs">
        <button class="code-tab ${state.activeCodeTab === "steps" ? "active" : ""}" data-ctab="steps">REPRO_STEPS.md</button>
        <button class="code-tab ${state.activeCodeTab === "dockerfile" ? "active" : ""}" data-ctab="dockerfile">Dockerfile</button>
        <button class="code-tab ${state.activeCodeTab === "yaml" ? "active" : ""}" data-ctab="yaml">reproducibility.yaml</button>
        <button class="code-tab ${state.activeCodeTab === "logs" ? "active" : ""}" data-ctab="logs">执行日志 (${(t.logs || []).length})</button>
      </div>
      <pre class="code-box">${esc(codeContent)}</pre>
    </div>
  `;

  panel.querySelectorAll(".code-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeCodeTab = btn.dataset.ctab;
      renderDetail();
    });
  });

  const btnApprove = document.getElementById("btn-approve-adapt");
  if (btnApprove) {
    btnApprove.onclick = async () => {
      await api(`/api/tasks/${t.task_id}/adaptation`, {
        method: "POST",
        body: JSON.stringify({ approved: true, user_note: "用户在仪表盘同意适配方案" }),
      });
      toast("已批准适配方案");
      await refreshAll();
    };
  }
  const btnReject = document.getElementById("btn-reject-adapt");
  if (btnReject) {
    btnReject.onclick = async () => {
      await api(`/api/tasks/${t.task_id}/adaptation`, {
        method: "POST",
        body: JSON.stringify({ approved: false, user_note: "用户拒绝适配方案" }),
      });
      toast("已暂停任务");
      await refreshAll();
    };
  }

  document.getElementById("btn-reprobe").onclick = async () => {
    toast("正在探查算力...");
    await api(`/api/tasks/${t.task_id}/probe`, { method: "POST" });
    await refreshAll();
    toast("算力探查完成");
  };

  const btnIngest = document.getElementById("btn-ingest-one");
  if (btnIngest) {
    btnIngest.disabled = !a || t.stage!=="completed";
    btnIngest.onclick = async () => {
      await api(`/api/tasks/${t.task_id}/kb`, { method: "POST", body: JSON.stringify({}) });
      toast("已归档，只有符合验证条件的记录会导出至 RSI");
      await refreshAll();
    };
  }

  document.getElementById("btn-delete-task").onclick = async () => {
    await api(`/api/tasks/${t.task_id}`, { method: "DELETE" });
    state.checkedTaskIds.delete(t.task_id);
    if (state.selectedTaskId === t.task_id) state.selectedTaskId = null;
    toast("已删除任务");
    await refreshAll();
  };

  const execute = document.getElementById("btn-run-cmd");
  const evaluate = document.getElementById("btn-evaluate");
  const codexReview = document.getElementById("btn-codex-review");
  if(codexReview){
    const output=document.getElementById("codex-review-result");
    const labels={finish:"可结束",revise_design:"调整实验设计",fix_execution:"修复执行",collect_evidence:"补充证据"};
    const showReview=(result)=>{
      output.textContent=[labels[result.next_action],result.summary,result.rationale].join("\n");
    };
    if(t.codex_review) showReview(t.codex_review);
    codexReview.onclick=async()=>{
      codexReview.disabled=true;
      output.textContent="Codex 正在分析实验…";
      try{
        t.codex_review=await api("/api/tasks/"+t.task_id+"/codex-review",{method:"POST",body:"{}"});
        showReview(t.codex_review);
      }catch(err){output.textContent=err.message;}
      finally{codexReview.disabled=false;}
    };
  }
  execute.disabled = !adapt?.approved || !rp || t.stage === "cancelled";
  evaluate.disabled = !t.metrics.some(m=>m.experiment_type==="main") || ["failed","cancelled","awaiting_adaptation_approval"].includes(t.stage);
  evaluate.onclick = async () => {
    evaluate.disabled=true;
    try {
      await api("/api/tasks/"+t.task_id+"/evaluate", {method:"POST", body:"{}"});
      await refreshAll();
      toast("已按现有实测值重新评估");
    } finally {evaluate.disabled=false;}
  };
  const script = document.getElementById("exec-script");
  script.value = state.scripts?.[t.task_id] || t.campaign?.script_path || "";
  const planInput = document.getElementById("experiment-plan");
  const preview = document.getElementById("preview-plan");
  const run = document.getElementById("run-plan");
  const review = document.getElementById("plan-review");
  const progress = document.getElementById("plan-progress");
  const stop = document.getElementById("stop-plan");
  const renderHistory = task => {
    progress.replaceChildren();
    const active=task.campaign?.history.some(step=>step.status==="running");
    stop.style.display=active?"":"none";
    stop.onclick=async()=>{
      await api("/api/tasks/"+t.task_id+"/campaign/"+task.campaign.run_id+"/stop",{method:"POST"});
      stop.disabled=true;
      stop.textContent="已请求停止";
    };
    const last=task.logs?.findLast(line=>line.startsWith("CURVE "));
    if(active && last) {
      const [_,seed,step,value]=last.split(" ");
      progress.textContent="最近观测 · 种子 "+seed+" · 第 "+step+" 步 · 准确率 "+value+"%";
    }
    if(task.stage==="cancelled") progress.textContent="清单已停止，保留已有记录。重新运行前请探查算力。";
    for (const step of task.campaign?.history || []) {
      const row = document.createElement("p");
      row.textContent = step.variant+" · "+({skipped:"跳过",running:"运行中",completed:"已完成",failed:"失败"}[step.status])+
        (step.mean==null?"":" · 均值 "+step.mean)+" · "+(step.error || step.reason);
      progress.append(row);
    }
  };
  if(t.campaign) {
    planInput.value=JSON.stringify(t.campaign.plan,null,2);
    renderHistory(t);
    execute.disabled=true;
    evaluate.disabled ||= !t.campaign.complete;
    execute.title="请另建任务执行清单外命令";
  }
  let approval="";
  script.oninput = planInput.oninput = () => { approval=""; run.disabled=true; review.textContent=""; review.style.display="none"; };
  const payload=()=>({script_path:script.value.trim(),plan:planInput.value.trim()?JSON.parse(planInput.value):null});
  const base="/api/tasks/"+t.task_id;
  if(t.pdf_path){
    const resolve=document.getElementById("resolve-assets");
    const prepare=document.getElementById("prepare-assets");
    const note=document.getElementById("asset-note");
    const display=()=>{
      const list=t.asset_manifest?.assets||[];
      note.textContent=[
        ...list.map(item=>item.name+" · "+item.repo+" @ "+item.revision+" · "+item.files.length+" 个文件"),
        t.asset_manifest?.notes,
        t.asset_receipt&&"已核验 "+t.asset_receipt.files.length+" 个文件"
      ].filter(Boolean).join("\n");
      prepare.disabled=!list.length;
    };
    if(t.asset_manifest) document.getElementById("paper-assets").open=true;
    display();
    const action=async(task,message)=>{
      resolve.disabled=prepare.disabled=true;
      note.textContent=message;
      try{
        await task();
        display();
      }catch(err){note.textContent=err.message;}
      finally{resolve.disabled=false;prepare.disabled=!t.asset_manifest;}
    };
    resolve.onclick=()=>action(async()=>{
      const pages=document.getElementById("pdf-pages").value.trim();
      t.asset_manifest=await api(base+"/assets/resolve",{method:"POST",body:JSON.stringify({
        focus:document.getElementById("pdf-focus").value.trim(),
        pages:pages?pages.split(/[,，\s]+/).map(Number):[],
        source_revision:document.getElementById("asset-source-revision").value.trim()||"main",
        source_files:document.getElementById("asset-source-files").value.trim().split(/[,，\s]+/).filter(Boolean)
      })});
      t.asset_receipt=null;
    },"Codex 正在核对论文、仓库和资源版本…");
    prepare.onclick=()=>action(async()=>{
      t.asset_receipt=await api(base+"/assets/prepare",{method:"POST",body:"{}"});
    },"正在检查缓存并核验缺失的文件…");
  }
  if(t.pdf_path){
    const btn=document.getElementById("generate-pdf");
    const focus=document.getElementById("pdf-focus");
    const pages=document.getElementById("pdf-pages");
    const note=document.getElementById("draft-note");
    const details=document.getElementById("draft-detail");
    const content=document.getElementById("draft-text");
    const showDraft=d=>{
      script.value=d.script_path;
      planInput.value=JSON.stringify(d.plan,null,2);
      approval="";
      run.disabled=true;
      document.getElementById("campaign-panel").open=true;
      note.textContent=d.calls.at(-1).model+" · 证据页 "+d.evidence_pages.join(", ")+" · "+d.settings.profile+"\n"+d.summary+
        (d.settings.profile==="mnist"?"\n批准后工作台将自动下载、校验并按需同步 MNIST。":"\n请先将相关数据放在执行目录的 data 子目录，核对依赖。")+
        "\n生成代码以当前用户权限执行，静态检查不能替代人工审查。";
      details.hidden=false;
      content.textContent=d.assumptions.join("\n")+"\n\n"+(d.source||"展开以读取源码");
      details.ontoggle=async()=>{
        if(details.open && !d.source){
          d.source=(await api(base+"/source")).source;
          content.textContent=d.assumptions.join("\n")+"\n\n"+d.source;
        }
      };
    };
    const provider=document.getElementById("pdf-provider");
    if(t.draft){
      focus.value=t.draft.focus;
      pages.value=t.draft.pages.join(",");
      provider.value=t.draft.calls.at(-1).provider||"deepseek";
      showDraft(t.draft);
    }
    btn.onclick=async()=>{
      btn.disabled=run.disabled=preview.disabled=true;
      note.textContent=provider.selectedOptions[0].textContent+" 正在分析论文与生成实现…";
      try{
        const result=await api(base+"/generate",{method:"POST",body:JSON.stringify({
          provider:provider.value,focus:focus.value.trim(),pages:pages.value.trim()?pages.value.trim().split(/[,，\s]+/).map(Number):[]
        })});
        t.draft=result;
        showDraft(result);
        review.textContent="";
        await previewPlan();
      }catch(err){note.textContent=err.message;}
      finally{btn.disabled=preview.disabled=false;}
    };
  }
  async function previewPlan(){
    run.disabled=true;
    preview.disabled=script.readOnly=planInput.readOnly=true;
    try {
      const info=await api(base+"/preview",{method:"POST",body:JSON.stringify(payload())});
      approval=info.approval;
      planInput.value=JSON.stringify(info.plan,null,2);
      const count=info.steps.length;
      review.style.display = "block";
      review.textContent=[
        "最多 "+count+" 项 × "+info.plan.seeds.length+" 个种子 · 每项超时 "+info.plan.timeout_sec+" 秒",
        "SHA-256 "+info.sha256,
        ...info.steps.map(s=>(s.kind==="diagnostic"?"条件执行":"必跑")+" · "+s.command),
        "运行将保存旧结果快照，并以本次结果重新评估。仅批准可信脚本。",
        adapt?.approved?"":"请先探查资源并完成适配审批"
      ].join("\n");
      run.disabled=!adapt?.approved || !rp || t.stage==="cancelled";
    } catch(e){review.style.display="block";review.textContent=e.message;}
    finally{preview.disabled=script.readOnly=planInput.readOnly=false;}
  };
  preview.onclick=previewPlan;
  run.onclick=async()=>{
    run.disabled=preview.disabled=execute.disabled=evaluate.disabled=script.readOnly=planInput.readOnly=true;
    run.textContent="执行中…";
    const timer=setInterval(async()=>{
      try { renderHistory(await api(base)); } catch { /* next poll will retry */ }
    },2000);
    try {
      const result=await api(base+"/campaign",{method:"POST",body:JSON.stringify({...payload(),approval})});
      toast(result.error || result.assessment?.one_line_summary || "清单已停止");
      await refreshAll();
    } catch(e) {
      review.textContent=e.message;
      preview.disabled=script.readOnly=planInput.readOnly=false;
      execute.disabled=!!t.campaign;
      evaluate.disabled=!t.metrics.length || !!(t.campaign && !t.campaign.complete);
    } finally { clearInterval(timer); run.textContent="批准清单并运行"; }
  };
  execute.onclick = async () => {
    const cmd = document.getElementById("exec-cmd-input").value.trim();
    if (!cmd) return toast("请输入要执行的命令");
    try {
      execute.disabled=true;
      execute.textContent="执行中…";
      state.scripts ??= {};
      state.scripts[t.task_id]=script.value.trim();
      toast("正在执行命令...");
      await api(`/api/tasks/${t.task_id}/execute`, {
        method: "POST",
        body: JSON.stringify({ command: cmd, stage: document.getElementById("exec-stage").value, script_path: script.value.trim() }),
      });
      await refreshAll();
      const updated=state.tasks.find(x=>x.task_id===t.task_id);
      toast(updated.error || updated.logs.at(-1));
    } catch (e) {
      execute.disabled=false;
      execute.textContent="执行命令";
      toast("执行失败：" + e.message);
    }
  };
}

async function renderKB() {
  const mod = document.getElementById("kb-filter-module").value;
  const cat = document.getElementById("kb-filter-cat").value;
  const qs = new URLSearchParams();
  if (mod) qs.set("rsi_module", mod);
  if (cat) qs.set("category", cat);
  const data = await api(`/api/kb?${qs.toString()}`);

  document.getElementById("kb-count-badge").textContent = data.total_entries || 0;
  document.getElementById("kb-export-banner").innerHTML =
    `RSI 对接导出文件：<code>${esc(data.rsi_export_path)}</code> · 当前共收录 <strong>${data.total_entries}</strong> 篇归档，只有已验证条目导出`;

  const grid = document.getElementById("kb-grid");
  if (!data.entries.length) {
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">
      <span class="empty-orb"><svg class="ico" style="width:22px;height:22px;" viewBox="0 0 24 24"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg></span>
      <strong style="color:var(--text);">当前筛选条件下暂无已入库论文</strong>
      <span>在复现仪表盘勾选已完成评估的论文或点击「确认归档」即可沉淀至此。</span>
    </div>`;
    return;
  }
  grid.innerHTML = data.entries
    .map(
      (e) => `
      <div class="kb-card">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px;">
          <div style="font-weight:600;font-size:15px;line-height:1.4;">${esc(e.title)}</div>
          <span class="badge ${e.verified ? "b-surpassed" : "b-neutral"}">${e.verified ? "✓ 已验证导出" : "仅归档备查"}</span>
        </div>
        <div class="one-line ${toneForAssessment(null, e.value_decision)}" style="margin:2px 0;">${esc(e.one_line_repro_summary || e.task_overview)}</div>
        <div class="badge-row">
          <span class="badge b-${e.value_decision}">${valueLabel(e.value_decision)}</span>
          ${(e.categories || []).map((c) => `<span class="badge b-cat">${esc(c)}</span>`).join("")}
        </div>
        <div class="muted"><strong>核心 Insight：</strong>${esc(e.core_insight)}</div>
        <div class="muted"><strong>对接 RSI 模块：</strong>${(e.rsi_modules || []).map(m => `<code>${esc(m)}</code>`).join(" ") || "—"}</div>
        <div class="muted"><strong>复现资产目录：</strong><span class="path-chip" title="${esc(e.repro_code_dir)}">${esc(e.repro_code_dir)}</span></div>
      </div>
    `
    )
    .join("");
}

async function refreshAll() {
  state.tasks = await api("/api/tasks");
  if (!state.selectedTaskId && state.tasks.length) {
    state.selectedTaskId = state.tasks[0].task_id;
  }
  updateKPIs();
  renderTaskList();
  renderDetail();
  await renderKB();
}

async function init() {
  const schema = await api("/openapi.json");
  if (!schema.paths?.["/api/tasks/{task_id}/generate"]) {
    document.getElementById("detail-panel").textContent="当前服务版本较旧。请打开已更新的工作台或重启本地服务。";
    return;
  }
  loadSSHForm();
  state.taxonomy = await api("/api/taxonomy");
  const catSel = document.getElementById("kb-filter-cat");
  state.taxonomy.forEach((c) => {
    const opt = document.createElement("option");
    opt.value = c.slug;
    opt.textContent = `${c.name_zh} (${c.slug})`;
    catSel.appendChild(opt);
  });

  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`view-${btn.dataset.view}`).classList.add("active");
    });
  });

  document.getElementById("kb-filter-module").onchange = renderKB;
  document.getElementById("kb-filter-cat").onchange = renderKB;

  document.getElementById("chk-select-all").onchange = (e) => {
    state.checkedTaskIds.clear();
    if (e.target.checked) state.tasks.filter(t=>t.assessment_version===2 && t.stage==="completed").forEach((t) => state.checkedTaskIds.add(t.task_id));
    renderTaskList();
  };

  document.getElementById("btn-batch-kb").onclick = async () => {
    const ids = Array.from(state.checkedTaskIds);
    await api("/api/kb/batch", { method: "POST", body: JSON.stringify({ task_ids: ids }) });
    state.checkedTaskIds.clear();
    toast(`已批量纳入 ${ids.length} 篇论文至知识库`);
    await refreshAll();
  };

  document.getElementById("btn-load-demo").onclick = async () => {
    await api("/api/demo/load", { method: "POST" });
    toast("已载入 3 篇示例复现案例");
    await refreshAll();
  };

  const modal = document.getElementById("modal-new-task");
  const pick = document.getElementById("nt-file");
  pick.onchange=async()=>{
    const file=pick.files[0];
    if(!file)return;
    const submit=document.getElementById("btn-submit-task");
    const path=document.getElementById("nt-pdf");
    path.value="";
    submit.disabled=pick.disabled=true;
    try{
      const result=await api("/api/uploads/pdf",{method:"POST",body:file,headers:{"Content-Type":"application/pdf"}});
      path.value=result.pdf_path;
      document.getElementById("nt-title").value=file.name.replace(/\.pdf$/i,"");
      toast("读入 "+result.pages+" 页，创建任务后可生成代码");
    }catch(err){toast(err.message);}
    finally{pick.value="";submit.disabled=pick.disabled=false;}
  };
  document.getElementById("btn-new-task").onclick = () => modal.classList.add("open");
  document.getElementById("btn-close-modal").onclick = () => modal.classList.remove("open");
  document.getElementById("btn-cancel-modal").onclick = () => modal.classList.remove("open");

  document.getElementById("btn-submit-task").onclick = async () => {
    const title = document.getElementById("nt-title").value.trim();
    if (!title) return toast("请填写论文标题");
    const target = document.getElementById("nt-target").value;
    const sshCfg = target === "ssh" ? getSavedSSH() || readSSHForm() : null;
    const created = await api("/api/tasks", {
      method: "POST",
      body: JSON.stringify({
        title,
        arxiv_id: document.getElementById("nt-arxiv").value.trim(),
        repo_url: document.getElementById("nt-repo").value.trim(),
        source_basis: document.getElementById("nt-source-basis").value,
        pdf_path: document.getElementById("nt-pdf").value.trim(),
        task_overview: document.getElementById("nt-overview").value.trim(),
        claimed_insight: document.getElementById("nt-insight").value.trim(),
        execution_target: target,
        ssh_config: sshCfg,
        requirement: {
          estimated_vram_gb: Number(document.getElementById("nt-vram").value || 24),
          estimated_hours_full: Number(document.getElementById("nt-hours").value || 2),
          base_model: document.getElementById("nt-base").value.trim(),
        },
      }),
    });
    modal.classList.remove("open");
    state.selectedTaskId = created.task_id;
    toast("任务已创建，正在探查算力...");
    await api(`/api/tasks/${created.task_id}/probe`, { method: "POST" });
    await refreshAll();
  };

  document.getElementById("btn-save-ssh").onclick = () => {
    localStorage.setItem(SSH_STORAGE_KEY, JSON.stringify(readSSHForm()));
    toast("已保存默认 SSH 主机配置");
  };

  document.getElementById("btn-test-ssh").onclick = async () => {
    const out = document.getElementById("ssh-probe-output");
    out.textContent = "正在连接远程主机并执行 nvidia-smi 探查...";
    const res = await api("/api/ssh/test", { method: "POST", body: JSON.stringify(readSSHForm()) });
    out.textContent = JSON.stringify(res, null, 2);
  };

  document.getElementById("btn-probe-local").onclick = async () => {
    const out = document.getElementById("ssh-probe-output");
    out.textContent = "正在探查本机硬件...";
    const res = await api("/api/resources/local");
    out.textContent = JSON.stringify(res, null, 2);
  };

  await refreshAll();
}

init();
