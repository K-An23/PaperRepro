import concurrent.futures
import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from test_pdf_agent import pdf

from paper_repro import assets, study
from paper_repro.desk_runner import expression, run
from paper_repro.desktop import create_app
from paper_repro.ledger import Ledger

BASE = "http://127.0.0.1:8791"
HEAD = {"origin": BASE, "X-Studio": "1", "Idempotency-Key": "test-desktop-012345"}


@pytest.fixture
def db(tmp_path):
    storage = Ledger(tmp_path)
    storage.init()
    return storage


def test_session_and_routes(tmp_path):
    app = create_app(tmp_path, workers=0)
    with TestClient(app, base_url=BASE) as c:
        assert c.get("/api/jobs").status_code == 401
        assert c.get("/", headers={"host": "invalid.example"}).status_code == 403
        assert c.get("/").status_code == 200
        assert c.post("/api/jobs", content=pdf()).status_code == 403
        c.headers.update(HEAD)
        assert c.post("/api/jobs", content=b"xxx").status_code == 400
        assert (
            c.post("/api/jobs", headers={"origin": "https://other.invalid"}, content=pdf()).status_code
            == 403
        )
        assert c.post("/api/tasks/q/execute", json={"command": "test"}).status_code == 404
        assert (
            c.post("/api/resources", json={"names": ["not registered"], "action": "add"}).status_code == 409
        )
        raw = pdf()
        key = c.post("/api/jobs", content=raw).json()["id"]
        assert c.post("/api/jobs", content=raw).json()["id"] == key
        assert c.post("/api/jobs?intensity=轻量", content=raw).status_code == 409
        assert len(c.get("/api/jobs").json()["rows"]) == 1
        assert c.post("/api/jobs/" + key, json={"action": "pause", "version": 1}).status_code == 202
        assert c.get("/api/jobs/" + key).json()["state"] == "已暂停"


def test_concurrent_claim_restart_fencing(db):
    key = db.submit("abc", "req", "标准")
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(db.claim, [str(i) for i in range(8)]))
    assert sum(bool(r) for r in rows) == 1
    old = next(r for r in rows if r)
    with db.connect(True) as c:
        c.execute("UPDATE jobs SET lease=0")
    new = Ledger(db.root).claim("new")
    assert new["id"] == key
    with pytest.raises(ValueError):
        db.commit(old, {}, "stale")
    db.control(key, "pause")
    assert db.commit(new, {"dispatch": "pending"}, "waiting") == "进行中"
    assert db.commit(new, {}, "saved") == "已暂停"


def test_batch_rollback_and_recovery(db):
    keys = []
    for i in [1, 2]:
        k = db.submit("hash", str(i), "标准")
        r = db.claim("test")
        db.commit(
            r, {"title": "paper " + str(i), "value": "有价值", "conclusion": "支持假设"}, "归档", "已完成"
        )
        keys.append(k)
    rows = {r["id"]: r["version"] for r in db.listing("library")["rows"]}
    with pytest.raises(ValueError):
        db.batch("library", "delete", {**rows, "missing": 1}, "")
    assert db.listing()["total"] == 2
    r = db.listing("library", "paper 1")["rows"][0]
    undo = db.batch("library", "delete", {r["id"]: r["version"]}, "")
    assert db.listing()["total"] == 1
    db = Ledger(db.root)
    db.batch("library", "undo", {}, undo["undo"])
    assert db.detail(keys[0], 1)["body"]["conclusion"] == "支持假设"
    with pytest.raises(ValueError):
        db.batch("library", "undo", {}, undo["undo"])


@pytest.mark.parametrize("expr", ["x.__class__", "__import__('os')", "(lambda: 1)()", "i ** 100", "[i]"])
def test_restricted_math(expr):
    with pytest.raises(ValueError):
        expression(expr)({"i": 1})


def test_receipt_reuse_and_recompute(tmp_path, monkeypatch):
    spec = {
        "mode": "numeric",
        "samples": 10,
        "k": 1,
        "seeds": [0],
        "label": "i%2",
        "prediction": "i%2 if i>0 else 1",
        "metric": "accuracy",
    }
    a = run(spec, tmp_path)
    monkeypatch.setattr("paper_repro.desk_runner.calculate", lambda x: pytest.fail("should reuse"))
    assert run(spec, tmp_path) == a
    assert study.score(spec, a["predictions"]) == [90]
    with pytest.raises(ValueError):
        study.score(spec, [[[1, 1]]])


def test_invalid_redirect():
    import httpx

    with pytest.raises(ValueError):
        assets.check_origin(httpx.Request("GET", "https://invalid.example.net/file"))


def test_pipeline(db, monkeypatch):
    doc = pdf()
    sha = hashlib.sha256(doc).hexdigest()
    (db.root / "uploads" / (sha + ".pdf")).write_bytes(doc)
    key = db.submit(sha, "req", "标准")
    monkeypatch.setattr(study, "find_source", lambda *a: ("未检索到", []))
    rule = {
        "samples": 10,
        "seeds": [0],
        "k": 1,
        "label": "i%2",
        "prediction": "i%2 if i>0 else 1",
        "metric": "accuracy",
        "target": 90,
    }
    plan = {
        "title": "test",
        "problem": "test",
        "items": [
            {
                "title": "main",
                "reference": "p1 90",
                "pages": [1],
                "parameters": "test",
                "mode": "numeric",
                "rules": [rule],
            }
        ],
    }

    def respond(prompt, evidence, **kw):
        if "allow_diagnostic" in evidence:
            return {
                "conclusion": "符合原文",
                "value": "有价值",
                "notes": ["一致"],
                "critique": "小样本",
                "evidence": "10条",
            }, {}
        return plan, {}

    monkeypatch.setattr(study.codex_cli, "request_json", respond)
    for i in (1, 2):
        study.Study(db, db.claim("test")).work()
        row = db.detail(key)
        assert row["state"] == "已完成", row["error"]
        assert row["body"]["items"][0]["trials"][0]["mean"] == 90
        assert row["published"] == i and db.listing("library")["total"] == 1
        if i == 1:
            db.control(key, "resume", feedback="复测")
    assert db.detail(key, 1)["body"]["feedback"] == ""


def test_receipt_unknown_cannot_restart(db):
    (db.root / "uploads" / "hash.pdf").write_bytes(b"stub")
    k = db.submit("hash", "req", "标准")
    row = db.claim("worker")
    db.commit(row, {"dispatch": "q"}, "pending", "已中断")
    with pytest.raises(ValueError):
        db.control(k, "restart")
    with pytest.raises(ValueError):
        db.batch("home", "delete", {k: db.detail(k)["version"]}, "")
    db.control(k, "resume")
    assert json.loads(db.claim("worker")["body"])["dispatch"] == "q"


def test_consistent_backup_after_restore(db):
    import sqlite3

    k = db.submit("hash", "req", "标准")
    row = db.claim("test")
    db.commit(row, {"value": "有价值", "conclusion": "实测", "items": []}, "归档", "已完成")
    db.backup()
    db.batch("home", "delete", {k: db.detail(k)["version"]}, "")
    with sqlite3.connect(next((db.root / "backups").glob("*.db"))) as saved:
        assert saved.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert saved.execute("SELECT id FROM jobs WHERE deleted=''").fetchone()[0] == k
        assert (
            json.loads(saved.execute("SELECT body FROM reports WHERE job=?", (k,)).fetchone()[0])[
                "conclusion"
            ]
            == "实测"
        )


def test_shared_download_verified_once(tmp_path):
    import time

    import httpx

    chunk = b"test artifact"
    calls = []

    def remote(request):
        calls.append(request.url)
        time.sleep(0.15)
        return httpx.Response(200, content=chunk)

    spec = {
        "path": "data.bin",
        "url": "https://huggingface.co/foo",
        "digest": hashlib.sha256(chunk).hexdigest(),
        "size": len(chunk),
    }
    with (
        httpx.Client(transport=httpx.MockTransport(remote)) as client,
        concurrent.futures.ThreadPoolExecutor(2) as pool,
    ):
        files = list(pool.map(lambda _: assets.obtain(client, tmp_path, spec), range(2)))
        assert len(calls) == 1
        assert files[0] == files[1] and files[0].read_bytes() == chunk
        files[0].write_bytes(b"bad")
        assert assets.obtain(client, tmp_path, spec).read_bytes() == chunk
        assert len(calls) == 2


def test_gpu_contention_and_replay(tmp_path, monkeypatch):
    from paper_repro import desk_runner

    calls = []

    def container(job, folder):
        calls.append(job["item"])
        return {"wait": "已启动隔离实验"} if len(calls) == 1 else {"metrics": {"score": 1}}

    monkeypatch.setattr(desk_runner, "container", container)
    job = {"mode": "docker", "gpu": "GPU-001", "item": "first"}
    other = {**job, "item": "second"}
    assert "wait" in run(job, tmp_path)
    assert "已有实验" in run(other, tmp_path)["wait"]
    assert run(job, tmp_path) == run(job, tmp_path)
    assert "metrics" in run(other, tmp_path)
    assert calls == ["first", "first", "second"]


def test_no_host_execution_without_isolation(tmp_path, monkeypatch):
    from paper_repro import desk_runner

    monkeypatch.setattr(desk_runner, "docker", lambda *a: pytest.fail("must not launch"))
    with pytest.raises(ValueError, match="固定摘要"):
        desk_runner.container({"image": "untrusted:latest"}, tmp_path)


def test_atomic_publish_recovers_from_windows_sharing_error(tmp_path, monkeypatch):
    from paper_repro import state

    target = tmp_path / "state.json"
    target.write_text("{}", encoding="utf8")
    replace = state.os.replace
    calls = []

    def busy_once(temp, dest):
        calls.append(temp)
        if len(calls) == 1:
            assert dest.read_text(encoding="utf8") == "{}"
            exc = PermissionError("sharing violation")
            exc.winerror = 5
            raise exc
        return replace(temp, dest)

    monkeypatch.setattr(state.os, "replace", busy_once)
    state.atomic_write_json(target, {"ok": True})
    assert len(calls) == 2
    assert json.loads(target.read_text(encoding="utf8")) == {"ok": True}


def test_import_keeps_conditional_assessment_and_unsolved_tasks_separate():
    from types import SimpleNamespace

    from paper_repro.desktop import summarize_history

    task = SimpleNamespace(assessment=None)
    assert summarize_history(task, {}) == ""
    task.assessment = SimpleNamespace(
        value_decision=SimpleNamespace(value="conditional"),
        statistical_support="old_internal_name",
        critical_review="缺少机制验证。",
        one_line_summary="old_internal_name",
    )
    task.metrics = [SimpleNamespace(paper_value=None)]
    report = {"items": [{"title": "方法 · 秩相关", "result": "0.82"}]}
    assert summarize_history(task, report) == "有价值"
    assert "有条件价值" in report["critique"]
    assert "0.82" in report["conclusion"]
    assert "old_internal_name" not in report["conclusion"] + report["evidence"]


def test_pdf_route_chinese_overview_retry_and_metadata_sync(tmp_path, monkeypatch):
    from urllib.parse import quote

    from paper_repro.desktop import sync_paper_metadata
    from paper_repro.paper_meta import detect_venue_from_pages, extract_title_from_first_page, is_chinese_overview
    from paper_repro.schemas import PaperTask, TaskStage
    from paper_repro.state import TaskStore

    # 1. Verify PDF route, filename header, and viewer-compatible CSP
    app = create_app(tmp_path, workers=0)
    raw = pdf()
    with TestClient(app, base_url=BASE) as c:
        assert c.get("/api/jobs/nonexistent/pdf").status_code == 401
        c.get("/")
        c.headers.update({**HEAD, "X-Paper-Filename": quote("colm2024-faith.pdf")})
        key = c.post("/api/jobs", content=raw).json()["id"]
        res = c.get(f"/api/jobs/{key}/pdf")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("application/pdf")
        assert "inline" in res.headers["content-disposition"]
        assert "colm2024-faith.pdf" in res.headers["content-disposition"]
        assert "object-src 'self'" in res.headers["content-security-policy"]
        assert res.content == raw
        detail = c.get(f"/api/jobs/{key}").json()
        assert detail["has_pdf"] is True
        assert detail["pdf_url"] == f"/api/jobs/{key}/pdf"

    # 2. Verify Chinese overview validation triggers format_correction retry in Study
    storage = app.state.db
    monkeypatch.setattr(study, "find_source", lambda *a: ("论文列出的候选仓库", []))
    attempts = []

    def respond(prompt, evidence, **kw):
        if "allow_diagnostic" in evidence:
            return {
                "conclusion": "实测结果与原文一致",
                "value": "有价值",
                "notes": ["准确率完全一致"],
                "critique": "样本规模较小",
                "evidence": "10 个样本精确匹配",
            }, {}
        attempts.append(evidence.get("format_correction", ""))
        problem = (
            "English abstract directly pasted without translation."
            if len(attempts) == 1
            else "本文研究二分类任务中预测规则对准确率的影响，通过确定性样本枚举检验主实验复现精度。"
        )
        return {
            "title": "Have Faith in Faithfulness: Going Beyond Circuit Overlap",
            "problem": problem,
            "authors": "Michael Hanna, Sandro Pezzelle, Yonatan Belinkov",
            "year": "2024",
            "venue": "COLM 2024",
            "venue_status": "PDF 首页标注 Published as a conference paper at COLM 2024",
            "arxiv_id": "2403.17806",
            "items": [
                {
                    "title": "主实验",
                    "reference": "p1 90",
                    "pages": [1],
                    "parameters": "默认设定",
                    "mode": "numeric",
                    "rules": [
                        {
                            "samples": 10,
                            "seeds": [0],
                            "k": 1,
                            "label": "i%2",
                            "prediction": "i%2 if i>0 else 1",
                            "metric": "accuracy",
                            "target": 90,
                        }
                    ],
                }
            ],
        }, {}

    monkeypatch.setattr(study.codex_cli, "request_json", respond)
    study.Study(storage, storage.claim("worker")).work()
    assert len(attempts) == 2 and "中文" in attempts[1]
    finished = storage.detail(key)
    assert finished["state"] == "已完成"
    assert finished["title"] == "Have Faith in Faithfulness: Going Beyond Circuit Overlap When Finding Model Mechanisms"
    assert is_chinese_overview(finished["body"]["problem"])
    assert finished["body"]["venue"] == "COLM 2024"
    assert "COLM 2024" in finished["body"]["citation"]
    assert "@inproceedings{" in finished["body"]["bibtex"]

    # 3. Verify historical multi-run sync replaces note-style titles & English page-1 dumps while preserving run_note
    store = TaskStore(tmp_path)
    pdf_path = tmp_path / "kramar.pdf"
    pdf_path.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    (tmp_path / "uploads" / (sha + ".pdf")).write_bytes(raw)
    for idx, suffix in enumerate(["", " · new prompt wording"], 1):
        tid = f"atp-run-{idx}"
        store.save(
            PaperTask(
                task_id=tid,
                title="AtP* · AtP approximation diagnostic" + suffix,
                arxiv_id="2403.00745",
                pdf_path=str(pdf_path),
                task_overview="2024-02-23 AtP*: An efficient and scalable method for localizing LLM behaviour",
                stage=TaskStage.COMPLETED,
            )
        )
        with storage.connect(True) as c:
            c.execute(
                """INSERT INTO jobs(id,digest,title,state,phase,intensity,target,updated,created,published,ended,summary,value,body)
                   VALUES(?,?,?,'已完成','历史记录','标准','',1,1,1,1,'历史结论','有价值',?)""",
                (
                    tid,
                    sha,
                    "AtP* · AtP approximation diagnostic" + suffix,
                    json.dumps({"problem": "2024-02-23 AtP*: English dump", "legacy": True, "items": []}),
                ),
            )
            c.execute(
                "INSERT INTO reports VALUES(?,1,1,?)",
                (tid, json.dumps({"problem": "2024-02-23 AtP*: English dump", "legacy": True, "items": []})),
            )
    sync_paper_metadata(storage)
    r1 = storage.detail("atp-run-1")
    r2 = storage.detail("atp-run-2", revision=1)
    assert r1["title"] == "AtP*: An efficient and scalable method for localizing LLM behaviour to components"
    assert r2["body"]["title"] == r1["title"]
    assert r1["body"]["run_note"] != r2["body"]["run_note"]
    assert "new prompt wording" in r2["body"]["run_note"]
    assert is_chinese_overview(r1["body"]["problem"]) and is_chinese_overview(r2["body"]["problem"])
    assert "arXiv:2403.00745" in r1["body"]["venue"]

    # 4. Verify deterministic first-page title & venue extraction
    sample_page = "Published as a conference paper at COLM 2024\nHave Faith in Faithfulness\nMichael Hanna\nAbstract"
    assert extract_title_from_first_page(sample_page) == "Have Faith in Faithfulness"
    assert detect_venue_from_pages({1: sample_page})["venue"] == "COLM 2024"
    assert detect_venue_from_pages({1: "Under review as a conference paper at ICLR 2025\nMy Paper"})["venue_verified"] is False
