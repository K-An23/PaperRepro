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


function active(report){
  return ["进行中","正在保存"].includes(report.state);
}

async function launch(id,intensity,feedback="",restart=false){
  await api("/api/tasks/"+id+"/research",{method:"POST",body:JSON.stringify({intensity,feedback,restart})});
  await refreshAll();
}

function updateKPIs(){
  const tasks=state.tasks;
  document.getElementById("kpi-total").textContent=tasks.length;
  document.getElementById("kpi-matched").textContent=tasks.filter(t=>t.report.items?.length && t.report.items.every(i=>i.status==="达标")).length;
  document.getElementById("kpi-valuable").textContent=tasks.filter(t=>active(t.report)).length;
  document.getElementById("kpi-inkb").textContent=tasks.filter(t=>t.in_kb).length;
}

function renderTaskList(){
  const list=document.getElementById("task-list");
  list.innerHTML=state.tasks.map(t=>{
    const r=t.report;
    return `<div class="task-card ${state.selectedTaskId===t.task_id?"selected":""}" data-id="${esc(t.task_id)}">
      <div class="task-title">${esc(t.title)}</div>
      <div class="one-line">${esc(r.conclusion||r.phase||"等待分析")}</div>
      <div class="badge-row"><span class="badge b-neutral">${esc(r.state||(t.stage==="completed"?"已完成":"待处理"))}</span>
      ${t.value?`<span class="badge b-neutral">${esc(valueLabel(t.value))}</span>`:""}</div></div>`;
  }).join("")||'<p class="muted">发布论文后可在此查看进度。</p>';
  list.querySelectorAll(".task-card").forEach(card=>card.onclick=()=>{
    state.selectedTaskId=card.dataset.id;
    state.experiment=0;
    renderTaskList();
    renderDetail();
  });
}

function renderDetail(){
  const panel=document.getElementById("detail-panel");
  const t=state.tasks.find(x=>x.task_id===state.selectedTaskId);
  if(!t){panel.textContent="请选择论文";return;}
  const r=t.report;
  const items=r.items||[];
  const done=items.filter(x=>["达标","未达标","无法进行"].includes(x.status)).length;
  const current=items[state.experiment]||items[0];
  const source=r.source||({hybrid:"参考仓库改写",official_code:"登记为官方实现",paper_from_scratch:"自行实现"})[t.source];
  const path=(label,value)=>value?`<p class="muted">${label}　<code>${esc(value)}</code></p>`:"";
  const scripts=[...new Set(items.flatMap(x=>x.scripts?.length?x.scripts:[x.script]).filter(Boolean))];
  panel.innerHTML=`<section class="research-report">
    <h2>${esc(t.title)}</h2><p>${esc(r.problem||"正在核对原文。")}</p>
    ${path("实验脚本",scripts.join("\n")||r.folder+"/drafts")}
    <p class="muted">${esc(source)}　${/^https:\/\/github\.com\//i.test(t.repo)?`<a href="${esc(t.repo)}" target="_blank" rel="noopener noreferrer">${esc(t.repo)}</a>`:esc(t.repo)}</p>
    <div class="sub-surface"><div class="toolbar"><strong>${esc(r.state||"历史记录")} · ${done} / ${items.length} 项已处理</strong>
    ${active(r)?'<button class="btn btn-sm btn-ghost" id="pause-job">暂停任务</button>':'<button class="btn btn-sm btn-ghost" id="continue-job">再次运行</button>'}</div>
    <progress max="${items.length||1}" ${items.length?'value="'+done+'"':""}></progress>
    ${active(r)?esc(r.phase):""}
    ${r.error?`<p class="alert-box alert-danger">${esc(r.error)}</p>`:""}
    <div hidden id="feedback-box"><textarea class="input" placeholder="补充意见，默认接续已有结果优化"></textarea>
    <button class="btn btn-sm btn-primary" id="confirm-job">继续优化</button></div></div>
    <h3>实验范围与结果</h3>
    <table><thead><tr><th>实验</th><th>进度或结论</th><th>说明</th></tr></thead>
    <tbody>${items.map(i=>`<tr><td>${esc(i.title)}</td><td>${esc(i.status)}</td><td>${esc(i.conclusion||i.reason||"")}</td></tr>`).join("")}</tbody></table>
    ${[["复现结论",r.conclusion],["统计证据",r.evidence],["批判性评判",r.critique]].map(([k,v])=>v?`<h3>${k}</h3><p>${esc(v)}</p>`:"").join("")}
    ${current?`<h3>子实验对比</h3><div class="toolbar">${items.map((i,n)=>`<button data-exp="${n}" class="btn btn-sm ${i===current?"btn-primary":"btn-ghost"}">${esc(i.title)}</button>`).join("")}</div>
    <div class="sub-surface"><strong>${esc(current.title)}</strong>
    ${current.diagnostic?"":`<p>论文结果　${esc(current.reference)}</p>`}
    <p>实测结果　${esc(current.result||current.status)}</p>
    ${current.downloads?.length?`<p>请按下方地址手动放置，再继续任务。</p>`:""}
    ${current.downloads?.length?current.downloads.map(file=>path("资源",file.name)+path("下载地址",file.url)+path("本机放置位置",file.path)).join(""):current.failure?"上游未返回可用下载地址。":""}
    <details><summary>实验参数 · 已记录 ${current.count||0} 组搜索</summary>${esc(current.parameters||"历史记录未提供完整参数")}</details>
    <p>${esc(current.conclusion)}</p>${path("脚本",current.scripts?.join("\n")||current.script)}${path("复现命令",current.command)}</div>`:""}
    <h3>文件位置</h3>${path("重放资产",t.bundle||r.folder)}${path("运行日志",r.folder+"/STATE.json")}${r.state?path("搜索记录",r.folder+"/research.json"):""}
    </section>`;
  panel.querySelectorAll("[data-exp]").forEach(b=>b.onclick=()=>{state.experiment=Number(b.dataset.exp);renderDetail();});
  const pause=panel.querySelector("#pause-job");
  if(pause)pause.onclick=async()=>{
    await api("/api/tasks/"+t.task_id+"/pause",{method:"POST"});
    await refreshAll();
  };
  const resume=panel.querySelector("#continue-job");
  if(resume)resume.onclick=()=>panel.querySelector("#feedback-box").hidden=false;
  panel.querySelector("#confirm-job").onclick=async()=>{
    const note=panel.querySelector("textarea").value.trim();
    await launch(t.task_id,r.intensity||"标准",note);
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
      <span>已完成的实测任务会自动归档。</span>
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
  state.tasks = await api("/api/research");
  if (!state.selectedTaskId && state.tasks.length) {
    state.selectedTaskId = (state.tasks.find(t=>active(t.report))||state.tasks.find(t=>t.report.state)||state.tasks[0]).task_id;
  }
  updateKPIs();
  renderTaskList();
  renderDetail();
  await renderKB();
}

async function init() {
  const schema = await api("/openapi.json");
  if (!schema.paths?.["/api/research"]) {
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
      toast("读入 "+result.pages+" 页，发布后自动规划实验");
    }catch(err){toast(err.message);}
    finally{pick.value="";submit.disabled=pick.disabled=false;}
  };
  document.getElementById("btn-new-task").onclick = () => modal.classList.add("open");
  document.getElementById("btn-close-modal").onclick = () => modal.classList.remove("open");
  document.getElementById("btn-cancel-modal").onclick = () => modal.classList.remove("open");

  document.getElementById("btn-submit-task").onclick = async () => {
    const title = document.getElementById("nt-title").value.trim();
    if (!document.getElementById("nt-pdf").value.trim()) return toast("请选择论文 PDF");
    if (!title) return toast("请填写论文标题");
    const target = document.getElementById("nt-target").value;
    const sshCfg = target === "ssh" ? getSavedSSH() || readSSHForm() : null;
    const created = await api("/api/tasks", {
      method: "POST",
      body: JSON.stringify({
        title,
        arxiv_id: document.getElementById("nt-arxiv").value.trim(),
        repo_url: document.getElementById("nt-repo").value.trim(),
        source_basis: "paper_from_scratch",
        pdf_path: document.getElementById("nt-pdf").value.trim(),
        task_overview: document.getElementById("nt-overview").value.trim(),
        claimed_insight: document.getElementById("nt-insight").value.trim(),
        execution_target: target,
        ssh_config: sshCfg,
        requirement: {
          estimated_vram_gb: Number(document.getElementById("nt-vram").value || 0),
          min_gpus: target==="ssh" || Number(document.getElementById("nt-vram").value)>0 ? 1 : 0,
          estimated_hours_full: Number(document.getElementById("nt-hours").value || 2),
          base_model: document.getElementById("nt-base").value.trim(),
        },
      }),
    });
    modal.classList.remove("open");
    state.selectedTaskId = created.task_id;
    toast("任务已创建，正在读取论文…");
    await launch(created.task_id, document.getElementById("intensity").value);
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
  setInterval(async()=>{
    if(state.tasks.some(t=>active(t.report)) && !document.querySelector("#feedback-box:not([hidden])")) await refreshAll();
  },3500);
}

init();
