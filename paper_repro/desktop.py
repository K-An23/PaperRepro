"""Local-only API. Never expose the legacy arbitrary-command router to the desktop."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .ledger import Ledger, aliases, encode, event, first, report_stats
from .paper_meta import KNOWN_PAPERS_BY_DIGEST, enrich_job_metadata
from .research import legacy
from .state import TaskStore
from .study import HIDDEN, LOCAL, probe

WEB = Path(__file__).resolve().parents[1] / "web"
Intensity = Literal["轻量", "标准", "深入"]


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Control(Data):
    action: Literal["pause", "resume", "restart"]
    feedback: str = Field(default="", max_length=3000)
    intensity: Intensity = "标准"
    version: int


class Group(Data):
    scope: Literal["home", "library", "resources"]
    action: Literal["delete", "undo", "folder", "value"]
    records: dict[str, int] = Field(default_factory=dict, max_length=100)
    value: str = Field(default="", max_length=120)


class Folder(Data):
    previous: str = Field(default="", max_length=80)
    name: str = Field(default="", max_length=80)


class Machine(Data):
    action: Literal["add", "probe", "pick"]
    names: list[str] = Field(default_factory=list, max_length=32)
    target: str = Field(default="", max_length=180)


def summarize_history(task, report):
    """Keep source files intact and avoid presenting old internal fields as a new verdict."""
    if not task.assessment:
        return ""
    assessment = task.assessment
    decision = assessment.value_decision.value
    report["original_value"] = decision
    if not report.get("state") or not report.get("conclusion"):
        report["conclusion"] = assessment.one_line_summary
    report.setdefault("evidence", assessment.statistical_support)
    report.setdefault("critique", assessment.critical_review)
    rows = report.get("items", [])
    if task.metrics and rows and not report.get("state"):
        first_metric = rows[0]
        label = first_metric["title"].split(" · ")[-1]
        result = first_metric.get("result")
        if all(m.paper_value is None for m in task.metrics):
            report["conclusion"] = (
                f"历史试跑中，{label}为 {result}。缺少同设定下的论文对照，暂不能判断是否达标。"
            )
            report["evidence"] = f"保留了 {len(rows)} 项历史测量，缺少足以验证机制的配套对照。"
        elif task.metrics[0].paper_value is not None:
            report["conclusion"] = (
                f"历史试跑中，{label}为 {result}，原文为 {first_metric['reference']}。仅凭差距无法判断机制是否成立。"
            )
            report["critique"] = "应先核对原文设定与复现实验是否一致，再结合消融和统计证据判断。"
    if decision == "conditional":
        report["critique"] = "旧版标记为有条件价值，只作探索性参考。" + report["critique"]
    return "有价值" if decision in ("valuable", "conditional") else "无价值"


def import_history(db):
    store = TaskStore(db.root)
    with db.connect() as c:
        if c.execute("SELECT 1 FROM prefs WHERE key='imported'").fetchone():
            return
    for t in store.list_tasks():
        if t.is_demo or t.title.startswith("[示例]"):
            continue
        folder = store.task_dir(t.task_id)
        path = folder / "research.json"
        try:
            j = json.loads(path.read_text(encoding="utf8")) if path.exists() else legacy(t, folder)
            if not j.get("items") and not t.metrics and not (t.pdf_path and Path(t.pdf_path).is_file()):
                continue
            j.update(title=t.title, repo=t.repo_url, folder=str(folder), legacy=True)
            if not j.get("source"):
                j["source"] = (
                    "旧记录列出了仓库，但未记录是否使用或修改源码。"
                    if t.repo_url
                    else "旧记录没有仓库及源码使用说明，无法核实。"
                )
            for x in j.get("items", []):
                x.setdefault("trials", [])
            value = summarize_history(t, j)
            total, done = report_stats(j)
            now = datetime.fromisoformat(t.updated_at.replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError, OSError):
            continue
        completed = t.stage.value == "completed" and j.get("state", "已完成") == "已完成"
        state = "已完成" if completed else "已中断"
        j.pop("detail", None)
        j.pop("error", None)
        j.pop("source_error", None)
        sha = ""
        if t.pdf_path and Path(t.pdf_path).is_file():
            raw = Path(t.pdf_path).read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            dest = db.root / "uploads" / (sha + ".pdf")
            if not dest.exists():
                dest.write_bytes(raw)
        elif t.arxiv_id:
            for known_sha, known_aid in KNOWN_PAPERS_BY_DIGEST.items():
                if known_aid == t.arxiv_id and (db.root / "uploads" / (known_sha + ".pdf")).is_file():
                    sha = known_sha
                    break
        pdf_file = (db.root / "uploads" / (sha + ".pdf")) if sha else None
        enrich_job_metadata(
            j,
            raw_title=t.title,
            arxiv_id=t.arxiv_id,
            pdf_path=pdf_file if pdf_file and pdf_file.is_file() else None,
            digest=sha,
        )
        if not completed:
            value = ""
        elif not value:
            value = j.get("value") if j.get("value") in ("有价值", "无价值") else "无价值"
        with db.connect(True) as c:
            c.execute(
                """INSERT OR IGNORE INTO jobs(id,digest,title,state,phase,intensity,target,updated,created,
                        done,total,published,ended,summary,value,body) VALUES(?,?,?,?,'历史记录','标准','',?,?,?,?,?,?,?,?,?)""",
                (
                    t.task_id,
                    sha,
                    j.get("title", t.title),
                    state,
                    now,
                    now,
                    done,
                    total,
                    int(completed),
                    now if completed else 0,
                    j.get("conclusion", "历史实验记录"),
                    value,
                    encode(j),
                ),
            )
            if completed:
                c.execute("INSERT OR IGNORE INTO reports VALUES(?,1,?,?)", (t.task_id, now, encode(j)))
            if t.ssh_config and t.ssh_config.host in aliases():
                c.execute("INSERT OR IGNORE INTO hosts(name) VALUES(?)", (t.ssh_config.host,))
    with db.connect(True) as c:
        c.execute("INSERT OR IGNORE INTO prefs VALUES('imported','1')")


def sync_paper_metadata(db):
    """Idempotently backfill formal paper title, Chinese overview, PDF link, venue, and citation."""
    store = TaskStore(db.root)
    tasks_by_id = {t.task_id: t for t in store.list_tasks()}
    arxiv_to_sha = {
        aid: sha
        for sha, aid in KNOWN_PAPERS_BY_DIGEST.items()
        if (db.root / "uploads" / (sha + ".pdf")).is_file()
    }
    with db.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT id,digest,title,body FROM jobs")]
        report_rows = [dict(r) for r in c.execute("SELECT job,revision,body FROM reports")]
    job_updates = []
    meta_by_job = {}
    for row in rows:
        key = row["id"]
        t = tasks_by_id.get(key)
        sha = row["digest"] or ""
        if not sha and t:
            if t.pdf_path and Path(t.pdf_path).is_file():
                raw = Path(t.pdf_path).read_bytes()
                sha = hashlib.sha256(raw).hexdigest()
                dest = db.root / "uploads" / (sha + ".pdf")
                if not dest.exists():
                    dest.write_bytes(raw)
            elif t.arxiv_id in arxiv_to_sha:
                sha = arxiv_to_sha[t.arxiv_id]
        body = json.loads(row["body"] or "{}")
        orig_body = encode(body)
        pdf_file = (db.root / "uploads" / (sha + ".pdf")) if sha else None
        raw_title = (t.title if t else "") or row["title"] or ""
        if raw_title != "正在读取论文" and (body.get("legacy") or "items" in body or body.get("pdf_pages")):
            enrich_job_metadata(
                body,
                raw_title=raw_title,
                arxiv_id=(t.arxiv_id if t else "") or body.get("arxiv_id", ""),
                pdf_path=pdf_file if pdf_file and pdf_file.is_file() else None,
                digest=sha,
                uploaded_via_ui=not bool(body.get("legacy")),
            )
        new_title = body.get("title") or row["title"]
        new_body = encode(body)
        meta_by_job[key] = (t, sha, pdf_file, raw_title)
        if sha != (row["digest"] or "") or new_title != row["title"] or new_body != orig_body:
            job_updates.append((sha, new_title, new_body, key))

    rep_updates = []
    for rep in report_rows:
        key = rep["job"]
        t, sha, pdf_file, raw_title = meta_by_job.get(key, (tasks_by_id.get(key), "", None, ""))
        rbody = json.loads(rep["body"] or "{}")
        orig_rbody = encode(rbody)
        enrich_job_metadata(
            rbody,
            raw_title=raw_title or rbody.get("title", ""),
            arxiv_id=(t.arxiv_id if t else "") or rbody.get("arxiv_id", ""),
            pdf_path=pdf_file if pdf_file and pdf_file.is_file() else None,
            digest=sha,
            uploaded_via_ui=not bool(rbody.get("legacy")),
        )
        new_rbody = encode(rbody)
        if new_rbody != orig_rbody:
            rep_updates.append((new_rbody, key, rep["revision"]))

    if job_updates or rep_updates:
        with db.connect(True) as c:
            for sha, new_title, new_body, key in job_updates:
                c.execute(
                    "UPDATE jobs SET digest=?,title=?,body=?,version=version+1 WHERE id=?",
                    (sha, new_title, new_body, key),
                )
            for new_rbody, key, rev in rep_updates:
                c.execute(
                    "UPDATE reports SET body=? WHERE job=? AND revision=?",
                    (new_rbody, key, rev),
                )
            event(c, "", "metadata")


def create_app(workspace=None, *, workers=2):
    db = Ledger(workspace)
    db.init()
    secret = secrets.token_urlsafe(32)
    pool = ThreadPoolExecutor(4)
    children = []

    def check_host(name):
        result = probe(name)
        with db.connect(True) as c:
            c.execute("UPDATE hosts SET body=?,checking=0 WHERE name=?", (encode(result), name))
            event(c, name, "resource")

    async def supervise(log):
        while True:
            children[:] = [p for p in children if p.poll() is None]
            while len(children) < workers:
                children.append(
                    await asyncio.to_thread(
                        subprocess.Popen,
                        [
                            sys.executable,
                            "-X",
                            "utf8",
                            "-m",
                            "paper_repro.study",
                            str(db.root.resolve()),
                            str(os.getpid()),
                        ],
                        creationflags=HIDDEN,
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=log,
                        cwd=WEB.parent,
                    )
                )
            await asyncio.sleep(3)

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(import_history, db)
        await asyncio.to_thread(db.backup)
        await asyncio.to_thread(sync_paper_metadata, db)
        with (db.root / "studio-worker.log").open("ab") as log:
            supervisor = asyncio.create_task(supervise(log))
            try:
                yield
            finally:
                supervisor.cancel()
                await asyncio.gather(supervisor, return_exceptions=True)
                for p in children:
                    if p.poll() is None:
                        p.terminate()
                for p in children:
                    await asyncio.to_thread(p.wait, timeout=8)
                pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="PaperRepro API", version="0.7.2", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.db = db

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if (
            not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::\d{1,5})?", host)
            or (origin and origin != "http://" + host)
            or request.headers.get("sec-fetch-site", "none") not in ("none", "same-origin")
        ):
            return JSONResponse({"detail": "拒绝非本机或跨站请求"}, 403)
        if request.url.path not in (
            "/",
            "/api/health",
            "/openapi.json",
            "/favicon.ico",
            "/studio.js",
            "/studio.css",
        ):
            if not secrets.compare_digest(
                request.cookies.get("paper_session", "").encode(), secret.encode()
            ):
                return JSONResponse({"detail": "会话已失效，请刷新页面"}, 401)
            if request.method != "GET" and (
                origin != "http://" + host or request.headers.get("x-studio") != "1"
            ):
                return JSONResponse({"detail": "拒绝未验证的修改请求"}, 403)
        if request.method == "POST":
            limit = 32 * 1024**2 if request.url.path == "/api/jobs" else 65536
            size = request.headers.get("content-length", "")
            if len(size) > 12 or not size.isascii() or not size.isdigit() or int(size) > limit:
                return JSONResponse({"detail": "请求过大或缺少长度，PDF 上限 32 MB"}, 413)
        response = await call_next(request)
        is_pdf = request.url.path.endswith("/pdf") and request.url.path.startswith("/api/jobs/")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'self'; object-src 'self'; base-uri 'none'; form-action 'self'"
            if is_pdf
            else "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(FileNotFoundError)
    async def missing_file(request, exc):
        return JSONResponse({"detail": str(exc)[:240]}, 404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)[:240]}, 409)

    @app.exception_handler(sqlite3.Error)
    async def busy(request, exc):
        return JSONResponse({"detail": "未能保存，请检查磁盘空间或稍后重试"}, 503)

    @app.get("/")
    def index():
        res = FileResponse(WEB / "studio.html")
        res.set_cookie("paper_session", secret, httponly=True, samesite="strict")
        return res

    @app.get("/favicon.ico", include_in_schema=False)
    def icon():
        return FileResponse(WEB.parent / "windows" / "PaperRepro.ico", media_type="image/x-icon")

    @app.get("/studio.js")
    def js():
        return FileResponse(WEB / "studio.js", media_type="text/javascript")

    @app.get("/studio.css")
    def css():
        return FileResponse(WEB / "studio.css", media_type="text/css")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": "0.7.2", "workers": sum(p.poll() is None for p in children)}

    @app.post("/api/jobs", status_code=202)
    async def submit(request: Request, intensity: Intensity = "标准"):
        key = request.headers.get("idempotency-key", "")
        if not re.fullmatch("[a-zA-Z0-9-]{12,80}", key):
            raise HTTPException(400, "缺少请求编号")
        data = await request.body()
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]:
            raise HTTPException(400, "请选择完整 PDF 文档")

        raw_name = unquote(request.headers.get("x-paper-filename", ""))[:180]

        def persist():
            sha = hashlib.sha256(data).hexdigest()
            target = db.root / "uploads" / (sha + ".pdf")
            if (
                not target.is_file()
                or target.is_symlink()
                or hashlib.sha256(target.read_bytes()).hexdigest() != sha
            ):
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
                    temp.write(data)
                    temp.flush()
                    os.fsync(temp.fileno())
                Path(temp.name).replace(target)
            return {"id": db.submit(sha, key, intensity, raw_name)}

        return await asyncio.to_thread(persist)

    @app.get("/api/jobs")
    def listing(
        scope: Literal["home", "library"] = "home",
        query: str = "",
        status: str = "",
        folder: str | None = None,
        days: int = Query(7, ge=1, le=365),
        offset: int = Query(0, ge=0),
        asc: bool = False,
    ):
        return db.listing(scope, query, status, folder, days, offset, 50, asc)

    @app.get("/api/jobs/{key}/pdf")
    def job_pdf(key: str):
        path, name = db.pdf_file(key)
        return FileResponse(
            path,
            media_type="application/pdf",
            filename=name,
            content_disposition_type="inline",
        )

    @app.get("/api/jobs/{key}")
    def detail(key: str, revision: int = 0):
        r = db.detail(key, revision)
        r["can_resume"] = bool(r["body"].get("legacy") is not True or db.can_resume(key))
        j = r["body"]
        j.pop("plans", None)
        j.pop("dispatch", None)
        for x in j.get("items", []):
            for name in (
                "manifest",
                "receipt",
                "draft",
                "pending",
                "previous",
                "execution_errors",
                "failure",
            ):
                x.pop(name, None)
        return r

    @app.post("/api/jobs/{key}", status_code=202)
    def control(key: str, req: Control):
        db.control(key, **req.model_dump())
        return {"id": key}

    @app.post("/api/batch")
    def batch(req: Group):
        return db.batch(**req.model_dump())

    @app.post("/api/folders")
    def folders(req: Folder):
        name = req.name.strip()
        with db.connect(True) as c:
            folders = json.loads(first(c, "SELECT value FROM prefs WHERE key='folders'")["value"])
            if name in folders or (not req.previous and not name):
                raise ValueError("文件夹重名或名称为空")
            if req.previous:
                if req.previous not in folders:
                    raise ValueError("找不到原文件夹")
                folders.remove(req.previous)
                c.execute("UPDATE jobs SET folder=?,version=version+1 WHERE folder=?", (name, req.previous))
            if name:
                folders.append(name)
            c.execute("UPDATE prefs SET value=? WHERE key='folders'", (encode(folders),))
            event(c, "", "folders")
        return {"ok": True}

    @app.get("/api/resources")
    def resources():
        with db.connect() as c:
            return {
                "hosts": [
                    dict(r, body=json.loads(r["body"]))
                    for r in c.execute("SELECT * FROM hosts WHERE deleted=''")
                ],
                "target": first(c, "SELECT value FROM prefs WHERE key='target'")["value"],
                "aliases": sorted(aliases()),
            }

    @app.post("/api/resources")
    def machines(req: Machine):
        pending = []
        with db.connect(True) as c:
            if req.action == "pick":
                if req.target:
                    host, _, gpu = req.target.partition("#")
                    info = first(c, "SELECT * FROM hosts WHERE name=? AND deleted=''", (host,))
                    if gpu and not any(g["uuid"] == gpu for g in json.loads(info["body"]).get("gpus", [])):
                        raise ValueError("设备不存在")
                c.execute("UPDATE prefs SET value=? WHERE key='target'", (req.target,))
            else:
                for name in set(req.names):
                    if req.action == "add":
                        if name not in aliases() | {LOCAL}:
                            raise ValueError("请使用本机 SSH 配置中已登记的别名")
                        c.execute("INSERT OR IGNORE INTO hosts(name) VALUES(?)", (name,))
                        c.execute(
                            "UPDATE hosts SET deleted='',version=version+1 WHERE name=? AND deleted!=''",
                            (name,),
                        )
                    if c.execute(
                        "UPDATE hosts SET checking=1 WHERE name=? AND deleted='' AND checking=0", (name,)
                    ).rowcount:
                        pending.append(name)
            event(c, "", "resource")
        for name in pending:
            pool.submit(check_host, name)
        return {"count": len(pending)}

    @app.get("/api/events")
    async def events(request: Request, since: int = 0):
        start = request.headers.get("last-event-id", str(since))

        def latest():
            with db.connect() as c:
                return c.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]

        async def stream():
            seq = int(start) if len(start) <= 20 and start.isascii() and start.isdigit() else 0
            while not await request.is_disconnected():
                n = await asyncio.to_thread(latest)
                if n != seq:
                    seq = n
                    yield f"id: {n}\ndata: {n}\n\n"
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.45)

        return StreamingResponse(stream(), media_type="text/event-stream")

    return app
