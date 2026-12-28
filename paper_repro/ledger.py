"""Durable desktop queue. All changes and their notifications share one transaction."""

import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .state import ensure_workspace


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def uid():
    return uuid.uuid4().hex


def aliases():
    path = Path.home() / ".ssh/config"
    if not path.is_file():
        return set()
    return {
        x
        for line in path.read_text("utf-8-sig", errors="ignore").splitlines()
        if re.match(r"^\s*Host\s+", line, re.IGNORECASE)
        for x in line.split("#")[0].split()[1:]
        if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,80}", x)
    }


def first(c, sql, args=()):
    row = c.execute(sql, args).fetchone()
    if row is None:
        raise ValueError("记录不存在或已移入回收站")
    return dict(row)


def event(c, key, kind):
    c.execute("INSERT INTO events(job,kind,at) VALUES(?,?,?)", (key, kind, time.time()))
    c.execute("DELETE FROM events WHERE seq <= (SELECT max(seq)-5000 FROM events)")


def report_stats(job):
    items = job.get("items", [])
    done = sum(i.get("status") in ("达标", "未达标", "无法进行") for i in items)
    return len(items), done


class Ledger:
    def __init__(self, root):
        self.root = ensure_workspace(root)
        self.db = self.root / "studio.db"

    @contextmanager
    def connect(self, write=False):
        c = sqlite3.connect(self.db, timeout=6, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def init(self):
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
              id TEXT PRIMARY KEY,request TEXT UNIQUE,digest TEXT,title TEXT,state TEXT,
              phase TEXT DEFAULT '',intensity TEXT,feedback TEXT DEFAULT '',target TEXT,
              generation INTEGER DEFAULT 1, owner TEXT, lease REAL DEFAULT 0,
              stop INTEGER DEFAULT 0,updated REAL,created REAL,done INTEGER DEFAULT 0,total INTEGER DEFAULT 0, eta REAL DEFAULT 0,
              version INTEGER DEFAULT 1,published INTEGER DEFAULT 0,ended REAL DEFAULT 0,
              summary TEXT DEFAULT '',value TEXT DEFAULT '',folder TEXT DEFAULT '',
              deleted TEXT DEFAULT '',error TEXT DEFAULT '',body TEXT DEFAULT '{}');
            CREATE INDEX IF NOT EXISTS recent ON jobs(deleted,updated DESC);
            CREATE TABLE IF NOT EXISTS reports(job TEXT,revision INTEGER,created REAL,body TEXT,
              PRIMARY KEY(job,revision));
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,job TEXT,kind TEXT,at REAL);
            CREATE TABLE IF NOT EXISTS hosts(name TEXT PRIMARY KEY,body TEXT DEFAULT '{}',deleted TEXT DEFAULT '',
              checking INTEGER DEFAULT 0, version INTEGER DEFAULT 1);
            CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY,value TEXT);
            INSERT OR IGNORE INTO prefs VALUES ('target',''),('folders','[]');
            CREATE TABLE IF NOT EXISTS trash(token TEXT PRIMARY KEY,scope TEXT,created REAL,binding TEXT,restored INTEGER DEFAULT 0);
            """)
            c.execute("UPDATE hosts SET checking=0 WHERE checking=1")

    def can_resume(self, key):
        with self.connect() as c:
            digest = first(c, "SELECT digest FROM jobs WHERE id=?", (key,))["digest"]
        return bool(digest) and (self.root / "uploads" / (digest + ".pdf")).is_file()

    def backup(self):
        # A daily snapshot of the ledger. Large immutable runs and PDFs remain separate.
        folder = self.root / "backups"
        folder.mkdir(exist_ok=True)
        target = folder / (time.strftime("%Y-%m-%d") + ".db")
        if target.exists():
            return
        tmp = target.with_suffix("." + uid() + ".part")
        dest = sqlite3.connect(tmp)
        try:
            with self.connect() as c:
                c.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("任务索引备份校验失败")
        finally:
            dest.close()
        tmp.replace(target)

    def pdf_file(self, key):
        with self.connect() as c:
            r = first(c, "SELECT digest,title,body FROM jobs WHERE id=? AND deleted=''", (key,))
        digest = r["digest"] or ""
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise FileNotFoundError("该记录尚未保存本地 PDF 原件")
        path = self.root / "uploads" / (digest + ".pdf")
        if not path.is_file() or path.is_symlink():
            raise FileNotFoundError("本地 PDF 文件不存在，请重新上传")
        with path.open("rb") as stream:
            h = hashlib.sha256()
            for part in iter(lambda: stream.read(1048576), b""):
                h.update(part)
            if h.hexdigest() != digest:
                raise ValueError("PDF 与任务保存的原件校验值不一致，无法打开")
        body = json.loads(r["body"] or "{}")
        raw_name = body.get("source_filename") or (r["title"] or "paper") + ".pdf"
        safe = re.sub(r'[\\/:*?"<>|\r\n]+', "_", Path(raw_name).name).strip(" ._") or "paper.pdf"
        if not safe.lower().endswith(".pdf"):
            safe += ".pdf"
        return path, safe

    def submit(self, digest, key, intensity, filename=""):
        with self.connect(True) as c:
            old = c.execute("SELECT id,digest,intensity FROM jobs WHERE request=?", (key,)).fetchone()
            if old:
                if (old["digest"], old["intensity"]) != (digest, intensity):
                    raise ValueError("相同请求编号对应了不同的内容")
                return old["id"]
            target = first(c, "SELECT value FROM prefs WHERE key='target'")["value"]
            job = uid()
            now = time.time()
            clean_name = Path(filename).name[:160] if filename else ""
            initial_body = encode({"source_filename": clean_name}) if clean_name else "{}"
            c.execute(
                """INSERT INTO jobs(id,request,digest,title,state,phase,intensity,target,updated,created,body)
                         VALUES(?,?,?,'正在读取论文','排队中','等待后台接收',?,?,?,?,?)""",
                (job, key, digest, intensity, target, now, now, initial_body),
            )
            event(c, job, "new")
            return job

    def claim(self, owner):
        now = time.time()
        with self.connect(True) as c:
            row = c.execute(
                """SELECT * FROM jobs WHERE deleted='' AND
               (state='排队中' OR (state='进行中' AND lease<?))
               ORDER BY created LIMIT 1""",
                (now,),
            ).fetchone()
            if not row:
                return
            c.execute(
                """UPDATE jobs SET owner=?,lease=?,state='进行中',phase=?,updated=?,version=version+1 WHERE id=?""",
                (owner, now + 35, "正在恢复并核对作业" if row["owner"] else "解析论文", now, row["id"]),
            )
            event(c, row["id"], "claim")
            return dict(row, owner=owner)

    def renew(self, key, owner):
        with self.connect(True) as c:
            return c.execute(
                "UPDATE jobs SET lease=? WHERE id=? AND owner=?", (time.time() + 35, key, owner)
            ).rowcount

    def commit(self, row, job, phase, state="进行中", error="", *, recovery=False):
        key = row["id"]
        total, done = report_stats(job)
        durations = [
            i["elapsed"] for i in job.get("items", []) if i.get("elapsed") and i["status"] != "无法进行"
        ]
        eta = (total - done) * sum(durations) / len(durations) if durations else 0
        now = time.time()
        with self.connect(True) as c:
            if recovery:
                # Local offline review only. Never race an active worker or overwrite a newer revision.
                r = first(
                    c,
                    """SELECT * FROM jobs WHERE id=? AND version=? AND generation=?
                    AND owner IS NULL AND state='已中断' AND deleted=''""",
                    (key, row["version"], row["generation"]),
                )
                if (
                    state not in ("已完成", "已中断")
                    or json.loads(r["body"]).get("dispatch")
                    or not total
                    or (state == "已完成" and (total != done or not job.get("measurements")))
                ):
                    raise ValueError("无法恢复未核验或仍在执行的实验")
            else:
                r = first(
                    c,
                    "SELECT * FROM jobs WHERE id=? AND owner=? AND generation=?",
                    (key, row["owner"], row["generation"]),
                )
            if r["stop"] and state in ("进行中", "已完成") and not job.get("dispatch"):
                state, phase = "已暂停", "已保存，下次从此处继续"
            published = r["published"]
            ended = r["ended"]
            summary = r["summary"]
            value = r["value"]
            if state == "已完成":
                published += 1
                ended = now
                summary = job["conclusion"]
                value = job["value"]
                c.execute("INSERT INTO reports VALUES(?,?,?,?)", (key, published, now, encode(job)))
            owner = row["owner"] if state == "进行中" else None
            c.execute(
                """UPDATE jobs SET title=?,body=?,phase=?,updated=?,state=?,owner=?,stop=?,error=?,
               summary=?,value=?,published=?,ended=?,total=?,done=?,eta=?,version=version+1 WHERE id=?""",
                (
                    job.get("title", r["title"]),
                    encode(job),
                    phase,
                    now,
                    state,
                    owner,
                    r["stop"] if owner else 0,
                    error,
                    summary,
                    value,
                    published,
                    ended,
                    total,
                    done,
                    eta,
                    key,
                ),
            )
            event(c, key, state)
            return state

    def control(self, key, action, feedback="", intensity="标准", version=None):
        with self.connect(True) as c:
            r = first(c, "SELECT * FROM jobs WHERE id=? AND deleted=''", (key,))
            if version is not None and r["version"] != version and action != "pause":
                raise ValueError("任务已更新，请刷新后再操作")
            if action == "pause":
                if r["state"] not in ("进行中", "排队中"):
                    raise ValueError("任务没有运行")
                c.execute(
                    """UPDATE jobs SET stop=(state='进行中'),state=CASE WHEN state='排队中'
                  THEN '已暂停' ELSE state END,version=version+1 WHERE id=?""",
                    (key,),
                )
            elif action in ("resume", "restart"):
                if r["state"] in ("排队中", "进行中"):
                    raise ValueError("已在运行")
                job = json.loads(r["body"])
                if not r["digest"] or not (self.root / "uploads" / (r["digest"] + ".pdf")).is_file():
                    raise ValueError("找不到原始 PDF，请重新上传")
                fresh = action == "restart" or r["state"] == "已完成"
                if fresh and job.get("dispatch"):
                    raise ValueError("上次执行尚未确认，请先恢复并核实")
                if fresh:
                    preserved = {
                        k: job[k]
                        for k in (
                            "source_filename",
                            "title",
                            "problem",
                            "publication",
                            "publication_url",
                            "publication_kind",
                            "imported_from_archive",
                            "arxiv_version",
                            "citation_complete",
                            "run_note",
                            "arxiv_id",
                            "external_url",
                            "pdf_source",
                            "pdf_pages",
                            "authors",
                            "year",
                            "venue",
                            "venue_status",
                            "venue_verified",
                            "citation",
                            "bibtex",
                        )
                        if k in job
                    }
                    job = preserved if action == "restart" else {**preserved, "baseline": r["published"]}
                elif job.get("legacy"):
                    job = {
                        "imported": job,
                        "imported_from_archive": True,
                        "run_note": job.get("run_note", ""),
                    }
                    fresh = True
                c.execute(
                    """UPDATE jobs SET generation=generation+?,state='排队中',feedback=?,
                  intensity=?,body=?,error='',phase='等待后台接收',stop=0,updated=?,version=version+1,
                  total=?,done=? WHERE id=?""",
                    (
                        int(fresh),
                        feedback or ("" if fresh else r["feedback"]),
                        intensity,
                        encode(job),
                        time.time(),
                        *report_stats(job),
                        key,
                    ),
                )
            else:
                raise ValueError("不支持的操作")
            event(c, key, action)

    def listing(
        self, scope="home", query="", status="", folder=None, days=7, offset=0, limit=50, asc=False
    ):
        filters = ["deleted=''"]
        args = []
        if scope == "library":
            filters.append("published>0")
            if folder is not None:
                filters.append("folder=?")
                args.append(folder)
            if status:
                filters.append("value=?")
                args.append(status)
        else:
            filters.append("(state!='已完成' OR ended>=?)")
            args.append(time.time() - days * 86400)
            if status:
                filters.append("state=?")
                args.append(status)
        if query:
            fields = ("venue", "authors", "run_note", "arxiv_id", "problem", "source_filename")
            search = "||' '||".join(
                ["title", "summary"]
                + [f"coalesce(json_extract(body,'$.{field}'),'')" for field in fields]
            )
            filters.append(f"instr(lower({search}),lower(?))>0")
            args.append(query)
        where = " WHERE " + " AND ".join(filters)
        order = ("ended" if scope == "library" else "(state='已完成') ASC, updated") + (
            " ASC" if asc else " DESC"
        )
        with self.connect() as c:
            c.execute("BEGIN")
            cols = "id,digest,eta,title,state,phase,done,total,summary,value,folder,version,ended,updated,stop,published,error,intensity,target"
            cols += ",json_extract(body,'$.venue','$.venue_verified','$.run_note','$.problem','$.external_url') AS metadata"
            rows = []
            for rec in c.execute(
                "SELECT " + cols + " FROM jobs" + where + " ORDER BY " + order + ",id LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ):
                d = dict(rec)
                digest = d.pop("digest", "") or ""
                venue, verified, note, overview, url = json.loads(d.pop("metadata"))
                has_pdf = bool(digest and (self.root / "uploads" / (digest + ".pdf")).is_file())
                d.update(
                    has_pdf=has_pdf,
                    pdf_url=f"/api/jobs/{d['id']}/pdf" if has_pdf else "",
                    venue=venue or "",
                    venue_verified=bool(verified),
                    run_note=note or "",
                    overview=overview or "",
                    external_url=url or "",
                )
                rows.append(d)
            return {
                "rows": rows,
                "total": c.execute("SELECT count(*) FROM jobs" + where, args).fetchone()[0],
                "archived": c.execute(
                    "SELECT count(*) FROM jobs WHERE published>0 AND deleted=''"
                ).fetchone()[0],
                "folders": json.loads(first(c, "SELECT value FROM prefs WHERE key='folders'")["value"]),
                "seq": c.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0],
            }

    def detail(self, key, revision=0):
        with self.connect() as c:
            c.execute("BEGIN")
            r = first(c, "SELECT * FROM jobs WHERE id=? AND deleted=''", (key,))
            if revision:
                r["body"] = first(
                    c, "SELECT body FROM reports WHERE job=? AND revision=?", (key, revision)
                )["body"]
            r["history"] = [
                dict(x)
                for x in c.execute(
                    "SELECT revision,created FROM reports WHERE job=? ORDER BY revision DESC", (key,)
                )
            ]
        r["body"] = json.loads(r["body"])
        digest = r.get("digest") or ""
        has_pdf = bool(digest and (self.root / "uploads" / (digest + ".pdf")).is_file())
        r["has_pdf"] = has_pdf
        r["pdf_url"] = f"/api/jobs/{key}/pdf" if has_pdf else ""
        for name in ("owner", "lease", "request", "digest"):
            r.pop(name, None)
        return r

    def batch(self, scope, action, records, value):
        table, col = ("hosts", "name") if scope == "resources" else ("jobs", "id")
        with self.connect(True) as c:
            if action == "undo":
                previous = first(c, "SELECT * FROM trash WHERE token=? AND restored=0", (value,))
                if previous["scope"] != scope:
                    raise ValueError("撤销范围不匹配")
                count = c.execute(
                    "UPDATE " + table + " SET deleted='', version=version+1 WHERE deleted=?", (value,)
                ).rowcount
                if previous["binding"] and count:
                    c.execute(
                        "UPDATE prefs SET value=? WHERE key='target' AND value=''", (previous["binding"],)
                    )
                c.execute("UPDATE trash SET restored=1 WHERE token=?", (value,))
                event(c, "", action)
                return {"count": count}
            if not records:
                raise ValueError("没有选择记录")
            token = uid()
            binding = ""
            for key, v in records.items():
                r = first(
                    c, f"SELECT * FROM {table} WHERE {col}=? AND deleted='' AND version=?", (key, v)
                )
                if table == "jobs" and scope == "library" and not r["published"]:
                    raise ValueError("仅支持归档论文")
                if action == "delete":
                    if table == "jobs" and (
                        r["state"] in ("进行中", "排队中") or json.loads(r["body"]).get("dispatch")
                    ):
                        raise ValueError("请先暂停任务并核实远端已停止，再删除")
                    if table == "hosts":
                        if c.execute(
                            """SELECT 1 FROM jobs WHERE (target=? OR instr(target,?||'#')=1)
                         AND state NOT IN ('已完成','已暂停') AND deleted=''""",
                            (key, key),
                        ).fetchone():
                            raise ValueError("主机仍有关联任务，请先停稳")
                        target = first(c, "SELECT value FROM prefs WHERE key='target'")["value"]
                        if target.split("#")[0] == key:
                            binding = target
                            c.execute("UPDATE prefs SET value='' WHERE key='target'")
                    c.execute(
                        f"UPDATE {table} SET deleted=?,version=version+1 WHERE {col}=?", (token, key)
                    )
                elif action in ("folder", "value") and scope == "library":
                    permitted = (
                        json.loads(first(c, "SELECT value FROM prefs WHERE key='folders'")["value"])
                        + [""]
                        if action == "folder"
                        else ["有价值", "无价值"]
                    )
                    if value not in permitted:
                        raise ValueError("分类无效")
                    c.execute(f"UPDATE jobs SET {action}=?,version=version+1 WHERE id=?", (value, key))
                else:
                    raise ValueError("无效操作")
            if action == "delete":
                c.execute("INSERT INTO trash VALUES(?,?,?,?,0)", (token, scope, time.time(), binding))
            event(c, "", action)
            return {"count": len(records), "undo": token if action == "delete" else None}
