"use strict";
const $ = (id) => document.getElementById(id),
  all = (s) => [...document.querySelectorAll(s)];
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const btn = (name, label, cls = "soft", disabled = false) =>
  '<button type=button class="' +
  cls +
  '" data-op="' +
  name +
  '" ' +
  (disabled ? "disabled" : "") +
  ">" +
  esc(label) +
  "</button>";
const opt = (s, value = s, active = false) =>
  '<option value="' + esc(value) + '" ' + (active ? "selected" : "") + ">" + esc(s) + "</option>";
const fmt = (t) => new Date(t * 1000).toLocaleString("zh-CN", { hour12: false });
const num = (n) => (typeof n !== "number" ? "—" : Number(n.toFixed(5)));
const busy = (r) => ["进行中", "排队中"].includes(r.state);
const badge = (s) => '<span class="pill" data-stage="' + esc(s) + '"><i></i>' + esc(s) + "</span>";
const bar = (p) => '<div class=bar><i style="width:' + Math.min(100, Math.max(0, p)) + '%"></i></div>';
const id = (r) => r.id || r.name;
const label = (r) => r.title || r.name;
const runLabel = (note) =>
  String(note || "")
    .replace("AtP* · AtP approximation diagnostic", "AtP 近似误差分析")
    .replace("new prompt wording", "更换提示词表述")
    .replace("Activation patching metrics", "激活修补指标")
    .replace("EAP and EAP-IG edge ranking", "EAP 与 EAP-IG 的边排序")
    .replace("official IOI", "原版 IOI 数据")
    .replace("Real GPU Test", "显卡测试");
const state = (r) => (r.stop ? "正在保存" : r.state);
const dialog = $("modal"),
  drawer = $("drawer");
let route = "home",
  previous = "home",
  selected = "",
  current,
  records = [],
  folders = [],
  mode = false,
  marks = new Set(),
  serial = 0;
let tab = "",
  days = 7,
  category = "",
  folder = null,
  offset = 0,
  revision = 0,
  visible = [],
  popupAction,
  toastTimer,
  searchTimer,
  resources;
let undo = {};
try {
  undo = JSON.parse(localStorage.getItem("paperUndo") || "{}") || {};
} catch {}
const selectors = { home: "list", library: "books", resources: "machines" };
function toast(text) {
  clearTimeout(toastTimer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  toastTimer = setTimeout(() => ($("toast").hidden = true), 4400);
}
async function api(path, data, headers = {}) {
  const response = await fetch(
    "/api/" + path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "X-Studio": "1",
            "Content-Type": data instanceof File ? "application/pdf" : "application/json",
            ...headers,
          },
          body: data instanceof File ? data : JSON.stringify(data),
        },
  );
  const json = await response.json();
  if (!response.ok)
    throw Error(typeof json.detail === "string" ? json.detail : "提交内容不符合要求，请检查输入");
  return json;
}
window.addEventListener("unhandledrejection", (e) => {
  e.preventDefault();
  toast(e.reason.message || "连接中断，请稍后重试");
});
function modal(title, body, action, confirm, destructive = false) {
  dialog.innerHTML =
    "<h2>" +
    esc(title) +
    "</h2>" +
    body +
    "<div class=row>" +
    btn("dismiss", "取消") +
    btn("confirm", action, "primary" + (destructive ? " danger" : "")) +
    "</div>";
  popupAction = confirm;
  dialog.showModal();
  dialog.querySelector("button").focus();
}
function animate(el) {
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches)
    el.animate(
      [
        { opacity: 0.55, translate: "0 5px" },
        { opacity: 1, translate: "0 0" },
      ],
      { duration: 185, easing: "ease-out" },
    );
}
function eta(r) {
  if (!busy(r) && r.state !== "已暂停") return "";
  if (r.stop) return "等待本步骤保存";
  if (r.total && r.done === r.total && busy(r)) return "正在整理证据，完成时间估算中";
  if (!r.total || !r.done || r.done >= r.total || !r.eta) return "剩余时间估算中";
  return (r.state === "已暂停" ? "恢复后约需 " : "预计还需 ") + Math.ceil(r.eta / 60) + " 分钟";
}
function changeFilter() {
  offset = 0;
  refresh();
}
function filterReset() {
  $("find").value = "";
  $("libquery").value = "";
  tab = category = "";
  folder = null;
  offset = 0;
}
function go(next, key = "") {
  if (next === "create") previous = route;
  mode = false;
  marks.clear();
  offset = 0;
  revision = 0;
  route = next;
  if (key) selected = key;
  history.replaceState(null, "", route === "report" ? "?report=" + encodeURIComponent(selected) : location.pathname);
  const dashboard = route === "home" || route === "report";
  $("dash").hidden = !dashboard;
  $("back").hidden = route !== "report";
  $("dash").classList.toggle("reading", route === "report");
  $("side").classList.remove("visible");
  for (const name of ["library", "resources", "create"]) $(name).hidden = next !== name;
  all("[data-route]").forEach((b) =>
    b.classList.toggle("active", b.dataset.route === (route === "report" ? "library" : route)),
  );
  animate($(dashboard ? "dash" : route));
  window.scrollTo(0, 0);
  refresh();
}
async function refresh() {
  const seq = ++serial,
    lib = route === "library";
  if (route === "resources" || route === "create") {
    const data = await api("resources");
    if (seq !== serial) return;
    resources = data;
    if (route === "create") $("defaultHost").textContent = "默认算力 · " + deviceLabel(data.target);
    else machines();
    return;
  }
  if (route === "report") {
    try {
      return await loadDetail(seq);
    } catch (e) {
      if (seq !== serial) return;
      go("library");
      toast("无法打开报告，已返回知识库。" + e.message);
      return;
    }
  }
  const args = new URLSearchParams({
    scope: route,
    query: $(lib ? "libquery" : "find").value.trim(),
    days,
    status: lib ? category : tab,
    offset,
    asc: $("sort").selectedIndex === 1,
  });
  if (lib && folder !== null) args.set("folder", folder);
  const data = await api("jobs?" + args);
  if (seq !== serial) return;
  if (!data.rows.length && offset > 0) {
    offset = 0;
    return refresh();
  }
  records = data.rows;
  folders = data.folders;
  $("libcount").textContent = "· " + data.archived;
  if (lib) library(data);
  else dashboard(data);
  const page = $(lib ? "kbpages" : "pages");
  page.innerHTML =
    data.total <= 50
      ? ""
      : btn("prevPage", "上一页", "soft", !offset) +
        "<small>" +
        (offset + 1) +
        "–" +
        (offset + records.length) +
        " / " +
        data.total +
        "</small>" +
        btn("nextPage", "下一页", "soft", offset + 50 >= data.total);
  bulk();
  if (!lib && selected) await loadDetail(seq);
}
function checkbox(r) {
  return !mode
    ? ""
    : '<label class=rowcheck><input type=checkbox class=tick aria-label="选择 ' +
        esc(label(r)) +
        '" data-key="' +
        esc(id(r)) +
        '" ' +
        (marks.has(id(r)) ? "checked" : "") +
        "></label>";
}
function bulk() {
  const rows = records.filter((r) => marks.has(id(r)));
  marks = new Set(rows.map(id));
  const k = route,
    host = k === "resources",
    lib = k === "library",
    n = marks.size;
  const manage = $("manage-" + k);
  manage.hidden = !records.length && !mode;
  manage.textContent = mode ? "退出管理" : "批量管理";
  manage.setAttribute("aria-expanded", String(mode));
  const panel = $(k + "Bar");
  const more = host
    ? btn("scan", "批量检测", "scan", !n)
    : lib
      ? btn("move", "归入文件夹", "move", !n) + btn("rate", "修改价值", "rate", !n)
      : "";
  panel.classList.toggle("hasChoice", n > 0);
  panel.innerHTML =
    (mode
      ? "<div class=selection><label><input type=checkbox class=master " +
        (records.length ? "" : "disabled") +
        ">全选本页可见项</label><strong>已选 " +
        n +
        " 项</strong>" +
        btn("clear", "取消选择", "clear", !n) +
        "<div class=multiops>" +
        more +
        btn("erase", host ? "批量移除" : "批量删除", "erase", !n) +
        "</div></div>"
      : "") +
    (undo[k]
      ? "<div class=restore>已移至回收站 · " +
        Number(undo[k].count) +
        " 项" +
        btn("undo", "撤销", "undo") +
        "</div>"
      : "");
  const master = panel.querySelector(".master");
  if (master) {
    master.checked = n > 0 && n === records.length;
    master.indeterminate = n > 0 && n < records.length;
  }
  all("#" + selectors[k] + " .tick").forEach((b) => {
    b.checked = marks.has(b.dataset.key);
    b.closest(".machine,.paperItem,.book").classList.toggle("marked", b.checked);
  });
}
async function batch(action, rows, value = "") {
  const scope = route;
  const out = await api("batch", {
    scope,
    action,
    records: Object.fromEntries(rows.map((r) => [id(r), r.version])),
    value,
  });
  if (out.undo) undo[scope] = out;
  if (action === "undo") delete undo[scope];
  localStorage.setItem("paperUndo", JSON.stringify(undo));
  marks.clear();
  toast((action === "undo" ? "已恢复 " : "已处理 ") + out.count + " 项");
  await refresh();
}
function manageRows(op) {
  const rows = records.filter((r) => marks.has(id(r))),
    host = route === "resources";
  if (!rows.length) return;
  if (op === "scan") return resource("probe", rows.map(id));
  const list = "<ul class=names>" + rows.map((r) => "<li>" + esc(label(r)) + "</li>").join("") + "</ul>";
  if (op === "erase") {
    const noun = host ? "台主机" : "篇论文",
      verb = host ? "移除" : "删除";
    modal(
      "确认" + verb + " " + rows.length + " " + noun + "？",
      "<p>" +
        { home: "仪表盘", library: "知识库", resources: "算力资源" }[route] +
        " · 仅处理本页以下选中记录。" +
        (host ? "保留服务器上的文件。" : "同步从列表和知识库隐藏。运行中任务请先暂停。") +
        "可撤销。</p>" +
        list,
      "确认" + verb + " " + rows.length + " 项",
      () => batch("delete", rows),
      true,
    );
  } else {
    const move = op === "move";
    modal(
      (move ? "归入文件夹" : "修改价值") + " · " + rows.length + " 篇",
      list +
        "<select id=choice>" +
        (move ? opt("未分类", "") + folders.map((x) => opt(x)).join("") : opt("有价值") + opt("无价值")) +
        "</select>",
      "确认",
      () => batch(move ? "folder" : "value", rows, $("choice").value),
    );
  }
}
function dashboard(data) {
  const active = tab || $("find").value.trim();
  $("total").textContent = data.total + " 篇";
  $("tabs").innerHTML = ["", "进行中", "已暂停", "已完成"]
    .map((s, i) => btn("tab" + i, s === "已完成" ? "最近完成" : s || "全部", s === tab ? "active" : ""))
    .join("");
  if (!records.some((r) => r.id === selected)) selected = records[0]?.id || "";
  const card = (r) =>
    "<div class=paperItem>" +
    checkbox(r) +
    '<button class="card ' +
    (r.id === selected ? "selected" : "") +
    '" data-key="' +
    esc(r.id) +
    '"><div class=row><b>' +
    esc(r.title) +
    "</b>" +
    badge(state(r)) +
    "</div>" +
    (r.venue || r.run_note
      ? "<div class=cardMeta>" +
        (r.venue ? '<span class="venueTag">' + esc(r.venue) + "</span>" : "") +
        (r.run_note ? '<small class="runTag">批次 · ' + esc(runLabel(r.run_note)) + "</small>" : "") +
        "</div>"
      : "") +
    "<p>" +
    esc(r.error || (busy(r) ? r.phase : r.summary || r.overview || r.phase)) +
    "</p><div class=flex><small>" +
    esc(r.value || "待判断") +
    "</small>" +
    bar((r.done * 100) / (r.total || 1)) +
    "<small>" +
    r.done +
    " / " +
    r.total +
    "</small></div><small class=eta>" +
    esc(eta(r) || (r.ended ? fmt(r.ended) : "")) +
    "</small></button></div>";
  const empty = active ? "没有符合条件的论文" : "当前暂无近期复现任务";
  $("list").innerHTML =
    records
      .filter((r) => r.state !== "已完成")
      .map(card)
      .join("") +
    (!tab || tab === "已完成"
      ? '<div class="row recent"><strong>最近完成</strong><select id=range>' +
        [1, 7, 30].map((d) => opt("近 " + d + " 天", d, days === d)).join("") +
        "</select></div>" +
        records
          .filter((r) => r.state === "已完成")
          .map(card)
          .join("")
      : "") +
    (!records.length
      ? "<div class=empty>" + empty + "<br>" + (active ? btn("clearFilters", "清除筛选") : "") + "</div>"
      : "") +
    btn("toKB", "查看全部已完成论文 ›", "soft full");
  $("main").hidden = !selected;
  $("noPaper").hidden = !!selected;
  if (!selected) {
    $("mobile").textContent = "查看论文列表　⌄";
    $("noPaper").innerHTML =
      "<h2>" +
      empty +
      '</h2><p>上传一篇论文开始复现，或打开知识库查看归档。</p><div class="flex wrap">' +
      (active ? btn("clearFilters", "清除筛选") : "") +
      btn("create", "＋ 加入项目", "primary") +
      btn("toKB", "打开知识库") +
      (undo.home ? btn("undo", "撤销上次删除") : "") +
      "</div>";
  }
}
function library(data) {
  $("val").innerHTML = ["", "有价值", "无价值"]
    .map((x, i) => btn("cat" + i, x || "全部归档", "folder " + (category === x ? "active" : "")))
    .join("");
  $("folders").innerHTML = [null, "", ...folders]
    .map((x, i) =>
      btn("dir" + i, x === null ? "所有文件夹" : x || "未分类", "folder " + (x === folder ? "active" : "")),
    )
    .join("");
  $("editTools").hidden = !folder;
  $("libtitle").textContent = (folder ?? (category || "全部论文")) || "未分类";
  $("libinfo").textContent = "共 " + data.total + " 篇 · 点击查看已发布的报告和历史修订";
  $("books").innerHTML =
    records
      .map(
        (r, i) =>
          "<section class=book><div class=row>" +
          checkbox(r) +
          "<span class=cap>报告 · 第 " +
          r.published +
          " 版</span>" +
          (r.venue ? '<span class="venueTag">' + esc(r.venue) + "</span>" : "") +
          "<small>" +
          fmt(r.ended) +
          '</small></div><button class=openBook data-key="' +
          esc(r.id) +
          '"><h2>' +
          esc(r.title) +
          "</h2>" +
          (r.run_note ? '<small class="runTag">实验批次 · ' + esc(runLabel(r.run_note)) + "</small>" : "") +
          "<p>" +
          esc(r.overview || r.summary) +
          "</p>" +
          (r.overview && r.summary && r.overview !== r.summary
            ? '<small class="verdictNote">复现结论 · ' + esc(r.summary) + "</small>"
            : "") +
          '<span class=chartLink>查看报告　›</span></button><div class="row bottom"><div class="flex wrap">' +
          ["value", "folder"]
            .map(
              (key) =>
                '<select aria-label="' +
                (key === "value" ? "价值判断" : "文件夹") +
                '" data-row="' +
                i +
                '" data-field="' +
                key +
                '">' +
                (key === "folder" ? ["", ...folders] : ["有价值", "无价值"])
                  .map((x) => opt(x || "未分类", x, r[key] === x))
                  .join("") +
                "</select>",
            )
            .join("") +
          "</div>" +
          (r.has_pdf
            ? '<a class="soft pdfBtn" target="_blank" rel="noopener noreferrer" href="' +
              esc(r.pdf_url) +
              '">打开 PDF ↗</a>'
            : /^https:\/\/arxiv\.org\/abs\/[\d.v]+$/.test(r.external_url || "")
              ? '<a class="soft pdfBtn" target="_blank" rel="noopener noreferrer" href="' +
                esc(r.external_url) +
                '">arXiv ↗</a>'
              : "") +
          "</div></section>",
      )
      .join("") ||
    '<div class="panel empty">' +
      (category || folder !== null || $("libquery").value
        ? "没有匹配的归档。" + btn("clearFilters", "清除筛选")
        : "暂无已完成论文。" + btn("create", "加入项目")) +
      "</div>";
}
function folderEdit(which) {
  const remove = which === "drop",
    old = which === "make" ? "" : folder;
  modal(
    remove ? "删除文件夹？" : old ? "重命名文件夹" : "新建文件夹",
    remove
      ? "论文将保留在未分类中。"
      : '<input id=foldername maxlength=80 placeholder="文件夹名称" value="' + esc(old) + '">',
    "确认",
    async () => {
      const name = remove ? "" : $("foldername").value.trim();
      if (!remove && !name) throw Error("请输入名称");
      await api("folders", { previous: old, name });
      folder = name || null;
      category = "";
      changeFilter();
    },
    remove,
  );
}

async function loadDetail(seq) {
  const r = await api("jobs/" + encodeURIComponent(selected) + "?revision=" + revision);
  if (seq !== serial) return;
  if (route === "report" && !revision && r.published) return loadRevision(r.published);
  const changed = current?.id !== r.id || current?.rev !== revision;
  current = { ...r, rev: revision };
  const j = r.body;
  $("main").hidden = false;
  $("noPaper").hidden = true;
  $("mobile").textContent = "切换论文 · " + r.title + "　⌄";
  $("title").textContent = j.title || r.title;
  $("title").classList.add("shortTitle");
  $("expandTitle").hidden = $("title").scrollHeight <= $("title").clientHeight + 1;
  $("expandTitle").textContent = "展开完整标题";
  $("meta").textContent =
    (revision ? "归档报告 · 第 " + revision + " 版" : "论文复现 · " + r.intensity + "搜索") +
    "　·　" +
    (j.legacy ? "历史运行" : r.target.split("#")[0] || "自动选择算力") +
    (j.run_note ? "　·　实验批次：" + runLabel(j.run_note) : "");
  const pdfTopLink = r.has_pdf
    ? '<a class="soft pdfBtn" target="_blank" rel="noopener noreferrer" href="' +
      esc(r.pdf_url) +
      '">打开原文 PDF' +
      (j.pdf_pages ? "（" + Number(j.pdf_pages) + " 页）" : "") +
      " ↗</a>"
    : "";
  $("actions").innerHTML =
    pdfTopLink +
    badge(state(r)) +
    (busy(r)
      ? btn("pause", r.stop ? "正在保存" : "暂停任务", "soft", !!r.stop)
      : r.can_resume
        ? btn("resume", r.state === "已完成" ? "继续优化" : "恢复任务", "primary")
        : btn("create", "缺少原文，重新上传"));
  $("problem").textContent = j.problem || (busy(r) ? r.phase : "尚无可核实的中文概述");
  const url = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/?$/.test(j.repo)
    ? '<a target="_blank" rel="noopener noreferrer" href="' + esc(j.repo) + '">' + esc(j.repo) + " ↗</a> "
    : "";
  const externalLink = (href, text) =>
    '<a target="_blank" rel="noopener noreferrer" href="' + esc(href) + '">' + esc(text) + " ↗</a>";
  const arxivUrl = /^https:\/\/arxiv\.org\/abs\/\d{4}\.\d{4,5}(v\d+)?$/.test(j.external_url || "")
    ? externalLink(j.external_url, "arXiv:" + j.arxiv_id + (j.arxiv_version || ""))
    : "";
  const verified =
    j.venue_verified &&
    /^https:\/\/(?:proceedings\.iclr\.cc|proceedings\.mlr\.press|openreview\.net|dblp\.org|doi\.org)\//.test(
      j.publication_url || "",
    );
  const sourceLink = verified
    ? externalLink(j.publication_url, j.publication_kind === "journal" ? "期刊记录" : "会议记录")
    : "";
  const citationLabel =
    !j.citation || j.citation_complete
      ? "文献引用"
      : j.publication_kind === "synthetic"
        ? "测试稿引用"
        : "引用草稿";
  const sourceText = r.has_pdf ? j.pdf_source || "本机上传" : "本地原件缺失";
  const showBib = !changed && $("provenance").querySelector(".bibBox")?.open;
  $("provenance").innerHTML =
    "<div><b>原文来源</b><span class=sourceLinks>" +
    esc(sourceText) +
    arxivUrl +
    "</span></div><div><b>会议或期刊</b><span class=sourceLinks>" +
    '<span class="venueTag ' +
    (j.venue_verified ? "verified" : "pending") +
    '">' +
    esc(j.venue || "待核验") +
    "</span>" +
    sourceLink +
    esc(j.venue_status || "正在核对原文") +
    "</span></div><div><b>" +
    citationLabel +
    "</b><span class=citeBlock><span class=citeText>" +
    esc(j.citation || "解析完成后生成引用") +
    "</span><span class=citeActions>" +
    (j.citation ? btn("copyCite", "复制引用", "soft tiny") : "") +
    (j.bibtex ? btn("copyBib", "复制 BibTeX", "soft tiny") : "") +
    "</span>" +
    (j.bibtex
      ? "<details class=bibBox " +
        (showBib ? "open" : "") +
        "><summary>查看 BibTeX 条目</summary><pre>" +
        esc(j.bibtex) +
        "</pre></details>"
      : "") +
    "</span></div><div><b>源码来源与使用</b><span>" +
    url +
    esc(j.source || "尚未核验") +
    " " +
    esc(j.revision || "") +
    "</span></div><div><b>实验根目录</b><code>" +
    esc(j.folder || "准备中") +
    "</code></div>";
  $("runmeta").innerHTML =
    (j.superseded_by ? '<p class="warn">这是一份较早中断的任务。后续任务已继续执行相关实验，<a href="?report=' + encodeURIComponent(j.superseded_by) + '">查看后续完整报告 ↗</a>。旧任务中的状态保留当时的记录。</p>' : "") +
    (r.error ? "<p class=warn>" + esc(r.error) + "</p>" : "") +
    (j.blank?.length
      ? "<p class=warn>第 " + esc(j.blank.join("、")) + " 页未提取到文字，可能需要 OCR。</p>"
      : "") +
    (r.history.length
      ? "<label>报告版本　<select id=history>" +
        (route === "home" ? opt("当前任务", 0, !revision) : "") +
        r.history
          .map((v) => opt("第 " + v.revision + " 版 · " + fmt(v.created), v.revision, revision === v.revision))
          .join("") +
        "</select></label>"
      : "");
  if (changed) {
    $("main").scrollTop = 0;
    $("q").value = "";
    $("report").open = route === "report";
    $("status").innerHTML = $("group").innerHTML = "";
  }
  const summary = j.conclusion || r.error || r.phase;
  $("report").innerHTML =
    "<summary><strong>" +
    (j.conclusion ? "复现结论" : "当前阶段") +
    "</strong><span>" +
    esc(summary) +
    "</span></summary><p><b>统计证据　</b>" +
    esc(j.evidence || "等待实测") +
    "</p><p><b>局限与归因　</b>" +
    esc(j.critique || "尚无结论") +
    "</p>";
  const items = j.items || [],
    done = items.filter((x) => ["达标", "未达标", "无法进行"].includes(x.status)).length;
  $("stats").innerHTML =
    "<small>已处理 " +
    done +
    " / " +
    items.length +
    " 项</small>" +
    bar((100 * done) / (items.length || 1)) +
    "<small class=eta>" +
    esc(revision ? "" : eta(r)) +
    "</small>" +
    badge(r.value || "待判断");
  for (const [key, property] of [
    ["group", "kind"],
    ["status", "status"],
  ]) {
    const past = $(key).value;
    $(key).innerHTML =
      opt(key === "group" ? "所有类型" : "全部状态", "") +
      [...new Set(items.map((x) => x[property]).filter(Boolean))].map((x) => opt(x, x, past === x)).join("");
  }
  renderRows();
  if (drawer.open && items[drawer.dataset.index]) openItem(+drawer.dataset.index);
}
function loadRevision(v) {
  revision = v;
  return loadDetail(++serial);
}
function metricLabel(k) {
  return { accuracy: "准确率（%）", mae: "平均绝对误差", mse: "均方误差" }[k] || k;
}
function prettyParams(params) {
  if (typeof params === "string") return params;
  if (!params || !params.metric) return "具体参数见运行清单";
  return (
    "样本数 " +
    params.samples +
    "　" +
    params.axis +
    " = " +
    params.k +
    "　" +
    metricLabel(params.metric) +
    "\n标签公式　" +
    params.label +
    "\n预测公式　" +
    params.prediction
  );
}
function resultText(x) {
  const t = x.trials?.[x.best ?? 0];
  if (t?.measures) return t.measures.map((m) => m.variant + " " + num(m.mean)).join("，");
  if (t?.metric && x.trials.length > 1) {
    const unit = t.metric === "accuracy" ? "%" : "";
    const series = x.trials.map((v) => num(v.mean) + unit);
    return (
      x.trials.length +
      " 个条件 · 实测 " +
      (series.length <= 6 ? series.join("、") : series.slice(0, 3).join("、") + "…")
    );
  }
  if (t?.metric)
    return (
      "实测 " +
      num(t.mean) +
      (t.metric === "accuracy" ? "%" : "") +
      (t.target != null ? " / 论文 " + num(t.target) + (t.metric === "accuracy" ? "%" : "") : "")
    );
  return x.result || x.conclusion || x.parameters || "等待执行";
}
function renderRows() {
  const j = current.body;
  $("table").className = $("density").value;
  visible = (j.items || [])
    .map((x, i) => ({ x, i }))
    .filter(
      ({ x }) =>
        (!$("group").value || x.kind === $("group").value) &&
        (!$("status").value || x.status === $("status").value) &&
        [x.title, x.reference, x.conclusion].join(" ").toLowerCase().includes($("q").value.toLowerCase()),
    );
  $("rows").innerHTML =
    visible
      .map(
        ({ x, i }) =>
          '<tr data-id="' +
          i +
          '" tabindex=0><td>' +
          esc(x.title) +
          "<small>" +
          esc(x.kind || "历史实验") +
          (x.basis ? " · " + esc(x.basis) : "") +
          (x.maps?.length ? "　↗ 查看热图" : x.series?.length || (x.trials?.length > 1 && x.trials[0]?.axis) ? "　↗ 查看曲线" : "") +
          "</small></td><td>" +
          badge(x.status) +
          "</td><td>" +
          (j.legacy && x.result ? "实测 " : "") +
          esc(resultText(x)) +
          "<small>" +
          (j.legacy && x.reference && !isNaN(x.reference) ? "论文 " : "") +
          esc(x.reference) +
          "</small></td><td>›</td></tr>",
      )
      .join("") ||
    '<tr><td colspan=4 class="empty emptyMessage">' +
      esc(j.items?.length ? "没有匹配的子实验" : current.error || current.phase) +
      "</td></tr>";
  $("foot").innerHTML =
    "显示 " +
    visible.length +
    " 项" +
    (j.folder ? "<br>运行记录及重放资产　<code>" + esc(j.folder) + "</code>" : "");
}
function curve(trials) {
  if (trials.length < 2 || !trials.every((t) => Number.isFinite(t.k) && Number.isFinite(t.mean))) return "";
  const t = trials.slice().sort((a, b) => a.k - b.k);
  const vals = t.flatMap((p) => [p.mean, p.target]).filter(Number.isFinite);
  const hi = Math.max(...vals),
    lo = Math.min(...vals);
  const x = (p) => 42 + (425 * (p.k - t[0].k)) / (t.at(-1).k - t[0].k || 1),
    y = (v) => 158 - (130 * (v - lo)) / (hi - lo || 1);
  return (
    "<div class=graph id=graph><b>" +
    esc(t[0].axis) +
    " · " +
    esc(metricLabel(t[0].metric)) +
    '</b><p><span style="color:#6ce2d0">● 实测</span>　<span style="color:#b7aafd">┄ 论文</span></p><svg viewBox="0 0 500 192" role=img aria-label="参数变化曲线"><path d="M40 18V160H475" stroke="#7284a4" fill="none"/>' +
    [lo, hi]
      .map(
        (n) =>
          '<text x="1" y="' + y(n) + '" fill="#b0bdda" font-size="11">' + Number(n.toPrecision(3)) + "</text>",
      )
      .join("") +
    ["target", "mean"]
      .map(
        (k, i) =>
          '<polyline stroke="' +
          (i ? "#6ce2d0" : "#b7aafd") +
          '" stroke-dasharray="' +
          (i ? "none" : "5 4") +
          '" fill="none" stroke-width="' +
          (i ? 2 : 5) +
          '" points="' +
          t
            .filter((p) => p[k] != null)
            .map((p) => x(p) + "," + y(p[k]))
            .join(" ") +
          '"/>',
      )
      .join("") +
    t
      .map(
        (p, i) =>
          '<circle cx="' +
          x(p) +
          '" cy="' +
          y(p.mean) +
          '" r="4" fill="#6ce2d0"/>' +
          (i % Math.ceil(t.length / 8) === 0
            ? '<text x="' + x(p) + '" y="179" text-anchor="middle" fill="#c6d3f2">' + esc(p.k) + "</text>"
            : "") +
          '<circle data-point="' +
          i +
          '" cx="' +
          x(p) +
          '" cy="' +
          y(p.mean) +
          '" r="11" fill="transparent"/>',
      )
      .join("") +
    '</svg><input type=range aria-label="选择曲线点" id=slider min=0 max="' +
    (t.length - 1) +
    '" value=0><p id=readout></p></div>'
  );
}
function readPoint() {
  const t = current.body.items[drawer.dataset.index].trials.slice().sort((a, b) => a.k - b.k)[
    $("slider").value
  ];
  $("readout").textContent = t.axis + " = " + t.k + "　实测 " + num(t.mean) + "　论文 " + num(t.target);
}
function drawMeasurements(item) {
  const panel = $("measured");
  if (!panel) return;
  const maps = item.maps || [], rows = maps.length ? maps : item.series;
  const limit = maps.length ? 1 : 2;
  const choices = rows.filter((_, i) => i % limit === 0).map((v,i) =>
    '<option value="'+i+'">'+esc(rows.slice(i*limit,(i+1)*limit).map(v=>v.label).join(" / "))+'</option>'
  );
  panel.innerHTML = '<select aria-label="选择测量条件">'+choices.join("")+'</select><div class=trace></div><p class=reading></p>';
  const picker = panel.querySelector("select"), trace=panel.querySelector(".trace"), readout=panel.querySelector(".reading");
  function paint() {
    const first = Number(picker.value) * limit, shown=rows.slice(first, first + limit);
    const values=shown.flatMap(v=>v.values.flat());
    const hi=Math.max(...values,0), lo=Math.min(...values,0);
    const colors=["#61e6cb","#bea5ff"];
    const format=v=>Number(v.toPrecision(5));
    if (maps.length) {
      const data=shown[0].values, ny=data.length,nx=data[0].length;
      const label=(r,c)=> ny===32 ? "头 "+Math.floor(r/8)+"."+r%8+" · 位置 "+c :
          ny===6 ? ["主体首词","主体中间词","主体末词","后继词","其余词","句末"][r]+" · 第 "+c+" 层" :
          "第 "+r+" 层 · 头 "+c;
      const level=Math.max(hi,-lo,1e-10);
      trace.innerHTML='<small>紫色为负，青色为正。点击色块查看数值。</small><svg viewBox="0 0 560 300" role=img aria-label="干预效应热图">'+
        data.map((row,r)=>row.map((v,c)=>'<rect x="'+(42+510*c/nx)+'" y="'+(8+258*r/ny)+'" width="'+(510/nx-0.6)+'" height="'+(258/ny-0.6)+'" fill="'+colors[Number(v<0)]+'" opacity="'+(0.13+0.87*Math.sqrt(Math.abs(v)/level))+'" data-cell="'+r+','+c+'"/>').join("")+
        (ny===32 && r%4 ? "" : '<text x="2" y="'+(12+258*(r+0.5)/ny)+'">'+(ny===32?Math.floor(r/8)+"."+r%8:ny===6?["首","中","末","后","余","尾"][r]:r)+'</text>')).join("")+
        data[0].map((_,i)=>i%Math.ceil(nx/12)?"":'<text x="'+(42+510*(i+0.5)/nx)+'" y="286" text-anchor="middle">'+i+'</text>').join("")+'</svg>';
      function show(r,c){readout.textContent=label(r,c)+"　实测 "+format(data[r][c]);}
      function cell(e){if(e.target.dataset.cell) show(...e.target.dataset.cell.split(",").map(Number));}
      trace.onclick=trace.onpointermove=cell;
      show(0,0);
    } else {
      const n=shown[0].values.length, x=i=>76+454*i/(n-1), y=v=>18+164*(hi-v)/(hi-lo || 1);
      trace.innerHTML='<svg viewBox="0 0 550 216" role=img aria-label="逐层干预效应">'+
        [hi,lo,0].filter((v,i,a)=>a.slice(0,i).every(w=>Math.abs(y(v)-y(w))>16)).map(v=>'<path d="M76 '+y(v)+'H530" stroke="#40526c"/><text x="0" y="'+(4+y(v))+'">'+Number(v.toPrecision(3))+'</text>').join("")+
        shown.map((row,j)=>'<polyline stroke="'+colors[j]+'" fill="none" stroke-width="2.5" points="'+row.values.map((v,i)=>x(i)+","+y(v)).join(" ")+'"/>').join("")+
        shown[0].values.map((_,i)=>i%Math.ceil(n/10)?"":'<text x="'+x(i)+'" y="204">'+i+'</text>').join("")+
        '</svg><input aria-label="选择层号" type=range min=0 max="'+(n-1)+'" value=0>';
      const slider=trace.querySelector("input");
      slider.oninput=()=>{readout.innerHTML="第 "+slider.value+" 层　"+shown.map((v,i)=>'<span style="color:'+colors[i]+'">'+esc(v.label)+" "+format(v.values[+slider.value])+'</span>').join("　")};
      slider.oninput();
      trace.querySelector("svg").onclick=e=>{
        const box=e.currentTarget.getBoundingClientRect();
        slider.value=Math.round(((e.clientX-box.left)*550/box.width-76)*(n-1)/454);
        slider.oninput();
      };
    }
  }
  picker.onchange=paint;
  const primary = Array.from(picker.options).findIndex(o=>o.textContent.includes("窗口 5"));
  if (primary >= 0) picker.selectedIndex = primary;
  paint();
}

function openItem(i) {
  const x = current.body.items[i],
    trials = x.trials || [],
    index = visible.findIndex((a) => a.i === i);
  drawer.dataset.index = i;
  const measured = x.maps?.length || x.series?.length;
  drawer.classList.toggle("wide", trials.length > 1 || !!measured);
  drawer.innerHTML =
    "<div class=row>" +
    btn("close", "× 关闭") +
    "<div class=flex>" +
    btn("prev", "上一项", "soft", index <= 0) +
    btn("next", "下一项", "soft", index < 0 || index >= visible.length - 1) +
    "</div></div><h2>" +
    esc(x.title) +
    "</h2>" +
    badge(x.status) +
    (x.basis ? "　" + esc(x.basis) : "") +
    "<div class=report>" +
    esc(x.conclusion || resultText(x)) +
    (x.result && x.conclusion ? "<p>实测　" + esc(x.result) + "</p>" : "") +
    "</div><p><b>原文依据　</b>" +
    esc(x.reference) +
    "　" +
    (x.pages?.length
      ? current.has_pdf
        ? "PDF " +
          x.pages
            .map(
              (p) =>
                '<a target="_blank" rel="noopener noreferrer" href="' +
                esc(current.pdf_url) +
                "#page=" +
                Number(p) +
                '">第 ' +
                Number(p) +
                " 页 ↗</a>",
            )
            .join("、")
        : esc("PDF 第 " + x.pages.join("、") + " 页")
      : "") +
    "</p><p class=verification>" +
    esc(x.verification) +
    "</p>" +
    (measured ? '<div class="graph" id="measured"></div>' : curve(trials)) +
    (trials.length ? "<h3>实验设置 · 已记录 " + trials.length + " 组</h3><p>" : "<h3>实验设置</h3><p>") +
    esc(x.parameters || "详见运行记录") +
    "</p>" +
    (x.downloads || [])
      .map((a) => "<p>" + esc(a.name) + "</p><pre>" + esc(a.url) + "\n" + esc(a.path) + "</pre>")
      .join("") +
    trials
      .map(
        (t, j) =>
          "<details " +
          (j === (x.best ?? 0) ? "open" : "") +
          "><summary>第 " +
          (j + 1) +
          " 组　" +
          (j === x.best ? "选用参数 · " : "") +
          esc(t.axis ? t.axis + " = " + t.k : t.parameters) +
          "</summary>" +
          (t.result
            ? "<p>历史实测　" + esc(t.result) + "</p><pre>" + esc(t.script) + "\n" + esc(t.command) + "</pre>"
            : (t.measures || [t])
                .map(
                  (m) =>
                    "<section class=sample><b>" +
                    esc(m.variant || metricLabel(m.metric)) +
                    "</b><p>实测 " +
                    esc(num(m.mean)) +
                    (x.diagnostic ? "" : "　论文 " + esc(num(m.target ?? m.reference))) +
                    "　标准差 " +
                    esc(num(m.sd)) +
                    "</p><p>种子 " +
                    esc(m.seeds?.join("、")) +
                    "　测量 " +
                    esc(m.values?.map(num).join("、")) +
                    "</p><p>执行设备　" +
                    esc(m.host || t.host || "历史任务") +
                    "</p><pre>" +
                    esc(m.script || t.script) +
                    "\n" +
                    esc(m.command || t.command) +
                    "</pre></section>",
                )
                .join("")) +
          "<pre>" +
          esc(prettyParams(t.parameters)) +
          "</pre></details>",
      )
      .join("") +
    (x.script || x.command ? "<pre>" + esc(x.script) + "\n" + esc(x.command) + "</pre>" : "");
  if (measured) drawMeasurements(x);
  if ($("slider")) {
    $("slider").oninput = readPoint;
    readPoint();
  }
  if (!drawer.open) drawer.showModal();
  drawer.scrollTop = 0;
}
function deviceLabel(target) {
  if (!target) return "自动选择";
  const [name, gpu] = target.split("#");
  const g = resources.hosts.find((x) => x.name === name)?.body.gpus?.find((g) => g.uuid === gpu);
  return name + (g ? " · GPU " + g.index + " · " + g.name : "");
}
async function resource(action, names = [], target = "") {
  await api("resources", { action, names, target });
  marks.clear();
  if (action === "pick") toast(target ? "新任务将使用 " + deviceLabel(target) : "已切换到自动选择");
  await refresh();
}
function machines() {
  const { hosts, target, aliases } = resources;
  $("aliases").replaceChildren(...aliases.map((a) => new Option(a, a)));
  records = hosts.filter((r) => r.name !== "本机");
  $("allHosts").disabled = !records.length;
  $("autoGPU").disabled = !target;
  $("recommend").textContent = "新任务 · " + deviceLabel(target);
  $("policy").textContent = "自动模式优先本机数值计算，容器任务按显存调度。";
  $("gpuCounts").textContent =
    records.length +
    " 台 SSH 主机 · " +
    hosts.reduce((s, h) => s + (h.body.gpus?.length || 0), 0) +
    " 张已检测 GPU";
  const local = hosts.find((x) => x.name === "本机");
  const device = (r, key, text) =>
    '<button class="soft ' +
    (target === key ? "chosen" : "") +
    '" data-device="' +
    esc(key) +
    '" ' +
    (target === key || r.body.error || r.checking ? "disabled" : "") +
    ">" +
    (target === key ? "当前设备" : esc(text)) +
    "</button>";
  const info = (r) =>
    "<small>" +
    esc(
      r.checking
        ? "检测中"
        : r.body.error ||
            (!r.body.at
              ? "等待检测"
              : fmt(r.body.at) + " · " + (r.body.docker ? "Docker 就绪" : "容器不可用，可运行数值实验")),
    ) +
    "</small>";
  const cards = (r) =>
    "<div class=devices>" +
    (r.body.gpus || [])
      .map(
        (g) =>
          '<button data-device="' +
          esc(r.name + "#" + g.uuid) +
          '" class="device ' +
          (target === r.name + "#" + g.uuid ? "chosen" : "") +
          '"><div class=row><b>GPU ' +
          g.index +
          "</b><span>" +
          g.usage +
          "%</span></div>" +
          bar(100 * (1 - g.free / g.total)) +
          "<small>" +
          esc(g.name) +
          "<br>空闲 " +
          num(g.free / 1024) +
          " GiB</small></button>",
      )
      .join("") +
    "</div>";
  $("hw").hidden = !local;
  if (local)
    $("hw").innerHTML = "<div>本机" + info(local) + "</div>" + cards(local) + device(local, "本机", "设为默认");
  $("machines").innerHTML =
    records
      .map(
        (r, i) =>
          "<div class=machine><div class=hostName>" +
          checkbox(r) +
          "<div><strong>" +
          esc(r.name) +
          "</strong>" +
          info(r) +
          "</div></div>" +
          badge(r.checking ? "探查中" : r.body.error ? "连接异常" : r.body.at ? "已连接" : "待检测") +
          cards(r) +
          "<div class=buttons>" +
          btn("probe" + i, "检测", "soft", r.checking) +
          device(r, r.name, "设为默认") +
          "</div></div>",
      )
      .join("") || "<div class=empty>尚未添加 SSH 主机，请选择已核验的 SSH 别名。</div>";
  bulk();
}

async function control(action) {
  const r = current;
  if (action === "pause") {
    await api("jobs/" + r.id, { action, version: r.version });
    toast("已记录暂停请求，等待安全保存");
    return refresh();
  }
  modal(
    "继续优化",
    '<label>补充意见<textarea id=feedback placeholder="默认保留已有结果，继续优化"></textarea></label><label>搜索强度<select id=strength>' +
      ["轻量", "标准", "深入"].map((s) => opt(s, s, s === r.intensity)).join("") +
      "</select></label><p>明确要求“重新跑”才会从头执行。已发布报告保留历史版本。</p>",
    "确认继续",
    async () => {
      const feedback = $("feedback").value.trim();
      const restart = /(?:^|[，。；\s])(?:请)?(?:重新跑|从头运行|重新运行)/.test(feedback);
      await api("jobs/" + r.id, {
        action: restart ? "restart" : "resume",
        version: r.version,
        feedback,
        intensity: $("strength").value,
      });
      filterReset();
      go("home", r.id);
    },
  );
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button,[data-id],[data-point]");
  if (!b || b.disabled) return;
  const d = b.dataset;
  if (d.route) return go(d.route);
  if (d.device) return resource("pick", [], d.device);
  if (d.point != null) {
    $("slider").value = d.point;
    return readPoint();
  }
  if (d.id != null) return openItem(+d.id);
  if (d.key) {
    if (mode) {
      if (marks.has(d.key)) marks.delete(d.key);
      else marks.add(d.key);
      return bulk();
    }
    if (route === "library") return go("report", d.key);
    selected = d.key;
    revision = 0;
    $("side").classList.remove("visible");
    animate($("main"));
    return refresh();
  }
  if (b.classList.contains("manage")) {
    mode = !mode;
    marks.clear();
    return refresh();
  }
  const op = d.op || b.id;
  if (op === "dismiss") return dialog.close();
  if (op === "confirm") {
    b.disabled = true;
    try {
      await popupAction();
      dialog.close();
    } catch (error) {
      b.disabled = false;
      let out = dialog.querySelector(".warn");
      if (!out) {
        out = document.createElement("p");
        out.className = "warn";
        dialog.append(out);
      }
      out.textContent = error.message;
    }
    return;
  }
  if (op === "copyCite" || op === "copyBib") {
    const text = op === "copyCite" ? current?.body?.citation : current?.body?.bibtex;
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.append(ta);
      ta.select();
      let copied = false;
      try {
        copied = document.execCommand("copy");
      } finally {
        ta.remove();
      }
      if (!copied) return toast("复制受限，请选中引用文本手动复制");
    }
    toast(op === "copyCite" ? "已复制文献引用格式" : "已复制 BibTeX 引用条目");
    return;
  }
  if (op === "mobile") return $("side").classList.toggle("visible");
  if (op === "expandTitle") {
    $("title").classList.toggle("shortTitle");
    b.textContent = $("title").classList.contains("shortTitle") ? "展开完整标题" : "收起标题";
    return;
  }
  if (op === "back" || op === "toKB") return go("library");
  if (op === "create") return go("create");
  if (op === "cancelNew") return go(previous);
  if (op === "pause" || op === "resume") return control(op);
  if (op === "clearFilters") {
    filterReset();
    return refresh();
  }
  if (op === "clear") {
    marks.clear();
    return bulk();
  }
  if (op === "undo") return batch("undo", [], undo[route].undo);
  if (["erase", "move", "rate", "scan"].includes(op)) return manageRows(op);
  if (["prevPage", "nextPage"].includes(op)) {
    offset += op === "prevPage" ? -50 : 50;
    return refresh();
  }
  if (op.startsWith("tab")) {
    tab = ["", "进行中", "已暂停", "已完成"][+op.slice(3)];
    return changeFilter();
  }
  if (op.startsWith("cat")) {
    category = ["", "有价值", "无价值"][+op.slice(3)];
    folder = null;
    return changeFilter();
  }
  if (op.startsWith("dir")) {
    folder = [null, "", ...folders][+op.slice(3)];
    return changeFilter();
  }
  if (["make", "rename", "drop"].includes(op)) return folderEdit(op);
  if (op === "local") return resource("add", ["本机"]);
  if (op === "autoGPU") return resource("pick");
  if (op === "allHosts") return resource("probe", records.map(id));
  if (op.startsWith("probe")) return resource("probe", [records[+op.slice(5)].name]);
  if (op === "close") return drawer.close();
  if (op === "prev" || op === "next")
    return openItem(
      visible[visible.findIndex((v) => v.i === +drawer.dataset.index) + (op === "prev" ? -1 : 1)].i,
    );
});
document.addEventListener("change", (e) => {
  const b = e.target;
  if (b.id === "range") {
    days = +b.value;
    return changeFilter();
  }
  if (b.id === "history") return loadRevision(+b.value);
  if (b.dataset.field) return batch(b.dataset.field, [records[+b.dataset.row]], b.value);
  if (b.classList.contains("master")) {
    marks = new Set(b.checked ? records.map(id) : []);
    return bulk();
  }
  if (b.classList.contains("tick")) {
    marks[b.checked ? "add" : "delete"](b.dataset.key);
    bulk();
  }
});
$("rows").onkeydown = (e) => {
  if (e.key === "Enter") e.target.click();
};
$("sort").onchange = changeFilter;
for (const f of ["q", "group", "status", "density"]) $(f).oninput = renderRows;
for (const f of ["find", "libquery"])
  $(f).oninput = () => {
    clearTimeout(searchTimer);
    serial++;
    marks.clear();
    bulk();
    $(route + "Bar")
      .querySelectorAll(".selection input,.selection button")
      .forEach((b) => (b.disabled = true));
    searchTimer = setTimeout(changeFilter, 140);
  };
$("addHost").onsubmit = async (e) => {
  e.preventDefault();
  await resource("add", [$("alias").value.trim()]);
  $("alias").value = "";
};
let token = crypto.randomUUID();
$("pdf").onchange = () => {
  $("filename").textContent = $("pdf").files[0]?.name || "点击选择或拖入一篇 PDF";
  token = crypto.randomUUID();
};
$("effort").onchange = () => {
  token = crypto.randomUUID();
};
$("newpaper").onsubmit = async (e) => {
  e.preventDefault();
  const button = $("newpaper").querySelector(".primary");
  if (button.disabled) return;
  button.disabled = true;
  try {
    const file = $("pdf").files[0];
    if (!file || file.size > 32 * 1024 ** 2) throw Error("请选择不超过 32 MB 的 PDF");
    const result = await api("jobs?intensity=" + encodeURIComponent($("effort").value), file, {
      "Idempotency-Key": token,
      "X-Paper-Filename": encodeURIComponent(file.name),
    });
    $("newpaper").reset();
    $("pdf").onchange();
    filterReset();
    go("home", result.id);
    toast("已入队，正在后台处理");
  } finally {
    button.disabled = false;
  }
};
const feed = new EventSource("/api/events");
feed.onopen = () => {
  $("connection").innerHTML = "<i></i>工作台在线";
  refresh();
};
feed.onerror = () => {
  $("connection").textContent = "正在重连";
};
feed.onmessage = () => {
  if (!dialog.open && !drawer.open) refresh();
};
dialog.onclose = drawer.onclose = () => refresh();
const requestedReport = new URLSearchParams(location.search).get("report");
if (requestedReport && /^[\w-]{1,100}$/.test(requestedReport)) go("report", requestedReport);
else go("home");
