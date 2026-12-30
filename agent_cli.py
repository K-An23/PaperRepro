"""Local, dependency-free agent entry point. Python 3.10+."""
import argparse
import json
from pathlib import Path
import sys
import http.client
import os
import re


def request(port, route, cookie=None):
    if not 1 <= port <= 65535:
        raise ValueError("端口超出范围")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
    try:
        conn.request("GET", route, headers={"Cookie": cookie} if cookie else {})
        res = conn.getresponse()
        if res.status != 200:
            raise RuntimeError("HTTP " + str(res.status))
        if route == "/":
            for name, value in res.getheaders():
                if name.lower() == "set-cookie" and value.startswith("paper_session="):
                    return value.split(";", 1)[0]
            raise RuntimeError("缺少工作台会话")
        return json.loads(res.read())
    finally:
        conn.close()


def pick(item, fields):
    return {key: item[key] for key in fields.split() if key in item}

ROOT = Path(__file__).resolve().parent


def main():
    cli = argparse.ArgumentParser(
        description="读取本机运行中的桌面工作台，默认端口 8791，可用 PAPER_REPRO_PORT 指定。所有查询严格只读；会话只保存在内存中。",
        usage="python agent_cli.py status | jobs [--offset N] | report ID [--export FILE] [--yes] | experiments ID | failures ID | resources",
    )
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("jobs").add_argument("--offset", type=int, default=0)
    rep = sub.add_parser("report")
    rep.add_argument("id")
    rep.add_argument("--export", dest="export_path", default="")
    rep.add_argument("--yes", action="store_true")
    sub.add_parser("experiments").add_argument("id")
    sub.add_parser("failures").add_argument("id")
    sub.add_parser("resources")
    args = cli.parse_args()
    port = int(os.getenv("PAPER_REPRO_PORT", "8791"))
    info = request(port, "/api/health")
    if info.get("status") != "ok" or "workers" not in info:
        raise RuntimeError("无法识别 PaperRepro 桌面服务")
    if args.command == "status":
        return pick(info, "status version workers")
    fields = "id title phase state done total updated ended version"
    if args.command in ("report", "experiments", "failures") and not re.fullmatch(r"[A-Za-z0-9_-]+", args.id):
        cli.error("任务 ID 无效")
    if args.command == "jobs" and args.offset < 0:
        cli.error("起始条数不能为负")
    session = request(port, "/")
    if args.command == "jobs":
        page = request(port, "/api/jobs?days=365&offset=" + str(args.offset), session)
        return {"total": page["total"], "rows": [pick(item, fields) for item in page["rows"]]}
    if args.command == "resources":
        data = request(port, "/api/resources", session)
        hosts = []
        for h in data.get("hosts") or []:
            body = h.get("body") or {}
            hosts.append({
                "name": h.get("name"),
                "gpus": [pick(g, "name uuid memory_total_mb status") for g in (body.get("gpus") or [])],
                "gpu_count": len(body.get("gpus") or []),
            })
        return {"target": data.get("target") or "", "hosts": hosts}
    row = request(port, "/api/jobs/" + args.id, session)
    body = row.get("body") or {}
    if args.command == "experiments":
        items = [pick(x, "id name title kind state status metric value error") for x in (body.get("items") or [])]
        return {"id": row.get("id"), "total": len(items), "items": items}
    if args.command == "failures":
        bad_states = ("failed", "error", "blocked", "未达标", "无法进行", "失败", "出错", "阻塞")
        failed_items = [
            pick(x, "id name title kind state status error")
            for x in (body.get("items") or [])
            if str(x.get("state") or x.get("status") or "").lower() in bad_states or x.get("error")
        ]
        return {
            "id": row.get("id"),
            "state": row.get("state"),
            "error": row.get("error") or body.get("error") or "",
            "failed_items": failed_items,
            "failed_count": len(failed_items),
        }
    out = {
        **pick(row, fields + " summary conclusion value error can_resume"),
        **pick(body, "conclusion problem run_note"),
    }
    if args.export_path:
        target = Path(args.export_path).expanduser()
        if target.exists() and not args.yes:
            raise RuntimeError(f"目标文件已存在：{target}（确认覆盖请加 --yes）")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"exported": str(target), "id": out.get("id"), "bytes": target.stat().st_size}
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
