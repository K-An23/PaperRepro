"""Check archived measurements against transfer digests and recompute the published comparisons."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .report import Review


def verify(folder: Path):
    root = folder / "verified"
    published = json.loads((folder / "report.json").read_text(encoding="utf8"))
    catalog = json.loads((root / "checksums.json").read_text(encoding="utf8"))
    for name, sha in catalog.items():
        path = root / name
        if path.name != name or path.is_symlink() or not path.is_file():
            raise ValueError(f"无效资产路径 {name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"校验失败 {name}")
    receipt = json.loads((root / "remote-hashes.json").read_text(encoding="utf8"))
    items = published["items"]
    job = {"items": [dict(item) for item in items if not item.get("diagnostic")]}
    review = Review(root, job)
    review.heads()
    review.facts(["xl", "large", "j"])
    review.math()
    if review.files != published["measurements"] or {k + ".json": v for k, v in review.files.items()} != receipt:
        raise ValueError("本地测量、远端传输记录与报告引用不一致")
    for expected, actual in zip(items, job["items"], strict=True):
        for field in ("title", "status", "basis", "result", "verification", "series", "maps"):
            if actual[field] != expected[field]:
                raise ValueError(f"{actual['title']} 未通过 {field} 复核")
    return len(receipt), Counter(x["status"] for x in items if not x.get("diagnostic"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path, help="包含 report.json 和 verified 子目录的运行目录")
    print(verify(parser.parse_args().folder))
