"""CLI entrypoint for PaperRepro."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from .server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="paper-repro", description="Autonomous paper reproduction dashboard & engine")
    sub = parser.add_subparsers(dest="cmd")

    serve_p = sub.add_parser("serve", help="Start PaperRepro web dashboard and API")
    serve_p.add_argument("--host", choices=("127.0.0.1", "localhost"), default="127.0.0.1")
    serve_p.add_argument("--port", type=int, default=8761)
    serve_p.add_argument("--workspace", default=None)

    args = parser.parse_args()
    if args.cmd in (None, "serve"):
        host = getattr(args, "host", "127.0.0.1")
        port = getattr(args, "port", 8761)
        ws = Path(args.workspace) if getattr(args, "workspace", None) else None
        app = create_app(workspace=ws)
        uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
