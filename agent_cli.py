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
    cli = argparse.ArgumentParser(description="读取本机运行中的桌面工作台，默认端口 8791，可用 PAPER_REPRO_PORT 指定。jobs 分页查看最近任务，report 读取单个结果摘要。会话只保存在内存中。", usage="python agent_cli.py status | jobs [--offset N] | report ID")
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("jobs").add_argument("--offset", type=int, default=0)
    sub.add_parser("report").add_argument("id")
    args = cli.parse_args()
    port = int(os.getenv("PAPER_REPRO_PORT","8791"))
    info = request(port, "/api/health")
    if info.get("status") != "ok" or "workers" not in info:
        raise RuntimeError("无法识别 PaperRepro 桌面服务")
    if args.command == "status":
        return pick(info, "status version workers")
    fields = "id title phase state done total updated ended version"
    if args.command == "report" and not re.fullmatch(r"[A-Za-z0-9_-]+", args.id):
        cli.error("任务 ID 无效")
    if args.command == "jobs" and args.offset < 0:
        cli.error("起始条数不能为负")
    session = request(port, "/")
    if args.command == "jobs":
        page = request(port, "/api/jobs?days=365&offset=" + str(args.offset), session)
        return {"total": page["total"], "rows": [pick(item, fields) for item in page["rows"]]}
    row = request(port, "/api/jobs/" + args.id, session)
    return {**pick(row, fields + " summary conclusion value error"),
            **pick(row.get("body") or {}, "conclusion problem run_note")}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False, allow_nan=False))
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
