"""Local recovery for a reviewed, interrupted run. No HTTP result injection."""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

from paper_repro.ledger import Ledger
from paper_repro.state import atomic_write_json

from .report import PDF, Review


def collect(key, complete=False):
    db = Ledger(None)
    row = db.detail(key)
    original, _ = db.pdf_file(key)
    if hashlib.sha256(Path(original).read_bytes()).hexdigest() != PDF:
        raise ValueError("不是本研究的论文版本")
    folder = db.root / "runs" / key / str(row["generation"])
    root = folder / "verified"
    job = row["body"]
    review = Review(root, job)
    review.heads()
    review.facts(["xl", "large", "j"] if complete else ["xl", "large"])
    if complete:
        review.math()
    remote = json.loads((root / "remote-hashes.json").read_text(encoding="utf8"))
    if any(remote.get(name + ".json") != sha for name, sha in review.files.items()):
        raise ValueError("远端与本地测量文件不一致")
    if complete and len(review.files) != len(remote):
        raise ValueError("存在未纳入复核的测量记录")
    for name in (
        "arithmetic_check.py",
        "heads.py",
        "docstrings.py",
        "mlp.py",
        "manifest.json",
        "prepare.py",
    ):
        src = Path(__file__).with_name(name)
        if src.exists():
            shutil.copyfile(src, root / name)
    catalog = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.iterdir()
        if p.is_file() and p.name not in ("checksums.json", "summary.json")
    }
    atomic_write_json(root / "checksums.json", catalog)
    job.update(
        folder=str(root),
        measurements=review.files,
        repo="https://github.com/redwoodresearch/Easy-Transformer",
        revision="ea15315d",
        source="未找到本文独立发布的完整仓库。采用附录 B 指定的 IOI 生成器，移除失效及未用导入。按论文重写修补算法，使用 Transformers 和 PyTorch。Docstring 参考 ACDC，年份使用 Hanna 的词表。原执行器缺少隔离环境，改由 Codex 编写专用脚本，经 SSH 执行并回收原始测量。",
        evidence="PairedFacts 145 对双向输入。IOI 500 条、年份 300 条，主种子 42，独立复测 43。文档字符串 200 条。注意力头按均值 ±2 个总体标准差筛选，按带符号集合严格比对。该阈值不是显著性检验。",
        critique="随机提示未公开逐样本清单。对照基线容差为概率 0.005、Logit 差 0.05。IOI 概率允许差 0.02，ABC 允许 0.00025。SI 联合修补的容差为 0.05。XL 全位置比值和联合峰值比对原文数字允许相对误差 10%。定性实验按效应方向判断。容差为本次复核约定。数值偏差不能用来否定方法。",
    )
    job["conclusion"] = (
        "已回收 GPT-2 small、large、XL 和四层注意力模型的实测。噪声改变头定位，负向效应可能被概率下界掩盖。GPT-J 待核验。"
    )
    if complete:
        review.finish()
    if complete:
        checks = Counter(x["status"] for x in job["items"] if not x.get("diagnostic"))
        job["evidence"] = (
            f"论文清单 36 项，其中 {checks['达标']} 项满足各自的核对条件，{checks['未达标']} 项未达标，{checks['无法进行']} 项无法逐项核对。另有 1 项补充诊断。定性达标只代表现象一致。"
            + job["evidence"]
        )
    totals = Counter(x["status"] for x in job["items"])
    print(totals)
    state = "已完成" if complete else "已中断"
    phase = "已归档" if complete else "已回收部分实测，等待独立 SSH 实验完成"
    json.dumps(job, allow_nan=False)
    db.commit(row, job, phase, state, recovery=True)
    atomic_write_json(folder / ("report.json" if complete else "partial.json"), job)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("key")
    parser.add_argument("--complete", action="store_true")
    args = parser.parse_args()
    collect(args.key, args.complete)
