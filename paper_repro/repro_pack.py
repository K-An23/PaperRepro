"""Deterministic reproduction bundle generator (reproducibility.yaml, Dockerfile, REPRO_STEPS.md)."""

from __future__ import annotations

import json
import shutil
import shlex
import yaml
from pathlib import Path

from .schemas import PaperTask
from .state import atomic_write_text


def build_reproducibility_yaml(task: PaperTask) -> str:
    payload = {
        "task_id": task.task_id,
        "paper_title": task.title,
        "arxiv_id": task.arxiv_id,
        "source_basis": task.artifact.source_basis,
        "repo_url": task.repo_url,
        "code_commit": task.artifact.code_commit or None,
        "seeds": task.artifact.seeds,
        "metrics": [m.model_dump(mode="json") for m in task.metrics],
        "commands": task.artifact.command_log,
        "campaign": task.campaign,
        "asset_manifest": task.artifact.asset_manifest,
        "asset_receipt": task.artifact.asset_receipt,
        "from_command_output": task.evaluated_from_run,
        "hardware": {
            "target": task.resource_profile.target if task.resource_profile else task.execution_target,
            "hostname": task.resource_profile.hostname if task.resource_profile else "",
            "gpus": [g.model_dump() for g in task.resource_profile.gpus] if task.resource_profile else [],
            "cuda": task.resource_profile.cuda_version if task.resource_profile else "",
            "python": task.resource_profile.python_version if task.resource_profile else "",
            "torch": task.resource_profile.torch_version if task.resource_profile else "",
        },
        "adaptation_applied": task.adaptation.model_dump() if task.adaptation else None,
        "bug_fixes": [b.model_dump() for b in task.artifact.bug_fixes],
        "code_vs_paper_diffs": task.artifact.code_vs_paper_diffs,
    }
    return yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)


def build_dockerfile(task: PaperTask) -> str:
    cuda_base = "pytorch/pytorch:2.4.1-cuda12.4-cudnn9-runtime"
    seed = task.artifact.seeds[0] if task.artifact.seeds else 42
    lines = [
        f"# Reproduction template for {task.task_id}",
        f"FROM {cuda_base}",
        "",
        "ENV DEBIAN_FRONTEND=noninteractive \\",
        f"    PYTHONHASHSEED={seed} \\",
        "    CUBLAS_WORKSPACE_CONFIG=:4096:8 \\",
        "    TOKENIZERS_PARALLELISM=false \\",
        "    HF_HOME=/workspace/.cache/huggingface",
        "",
        "WORKDIR /workspace",
        "RUN apt-get update && apt-get install -y --no-install-recommends git curl && rm -rf /var/lib/apt/lists/*",
        "",
        "COPY requirements.txt /workspace/requirements.txt",
        "RUN pip install --no-cache-dir -r /workspace/requirements.txt",
        "",
        "COPY src/ /workspace/src/",
        "COPY reproducibility.yaml /workspace/reproducibility.yaml",
        "",
        'CMD ["bash", "/workspace/src/run_repro.sh"]',
    ]
    return "\n".join(lines) + "\n"


def build_repro_steps_md(task: PaperTask) -> str:
    lines = [
        f"# 实验记录与重放步骤：{task.title}",
        "",
        f"- **任务 ID**：`{task.task_id}`",
        f"- **声明来源（尚未核实）**：`{task.artifact.source_basis}`（若有源码以源码为准、论文为辅）",
        f"- **随机种子**：`{task.artifact.seeds}`",
        f"- **源码仓库**：{task.repo_url or '无官方源码，按论文方法独立复现'}",
        "",
        "## 1. 环境与硬件记录",
    ]
    if task.resource_profile:
        rp = task.resource_profile
        gpu_desc = ", ".join(f"{g.name} ({g.memory_total_mb}MB)" for g in rp.gpus) or "CPU"
        lines.extend([
            f"- 目标环境：`{rp.target}` ({rp.hostname})",
            f"- GPU：`{gpu_desc}`",
            f"- Python / PyTorch / CUDA：`{rp.python_version}` / `{rp.torch_version}` / `{rp.cuda_version}`",
        ])
    else:
        lines.append("- 尚未记录硬件探查快照。")

    if task.campaign:
        lines.extend(["", "清单重放请在包目录运行 python replay.py。脚本会校验源码指纹和逐种子结果。"])
        for arm in task.campaign["history"]:
            lines.append(f"- {arm['variant']} · {arm['status']} · {arm['reason']}")
    if task.adaptation and task.adaptation.needed:
        lines.extend([
            "",
            "## 2. 算力适配配置（已获用户确认）",
            f"- 原因：{task.adaptation.reason}",
            f"- 结论影响评估：{task.adaptation.conclusion_impact_analysis}",
            "```yaml",
            yaml.safe_dump(task.adaptation.adapted_setting, allow_unicode=True, sort_keys=False).strip(),
            "```",
        ])

    if task.artifact.bug_fixes:
        lines.extend(["", "## 3. 源码 Bug 修复记录（保持原逻辑不变）"])
        for bf in task.artifact.bug_fixes:
            lines.append(f"- `{bf.file_path}`：{bf.issue} → {bf.fix_summary}")

    lines.extend(["", "## 4. 成功执行的命令（外部数据、模型及依赖需单独准备）", "```bash"])
    if task.artifact.command_log:
        lines.extend(task.artifact.command_log)
    else:
        lines.append("# 未记录成功命令，无法重放")
    lines.append("```")

    if task.metrics:
        lines.extend([
            "",
            "## 5. 实验结果对比（主实验 + 消融实验）",
            "",
            "| 类型 | 实验变体 | 指标 | 论文值 | 复现均值±标准差 | 差距 | 判定 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ])
        for m in task.metrics:
            pv = f"{m.paper_value:.4f}" if m.paper_value is not None else "-"
            rv = f"{m.repro_mean:.4f} ± {m.repro_std:.4f}" if m.repro_std is not None else str(m.repro_mean)
            dp = f"{m.delta_pct:+.2f}%" if m.delta_pct is not None else "-"
            lines.append(f"| {m.experiment_type} | {m.variant_name} | {m.metric_name} | {pv} | {rv} | {dp} | {m.status.value} |")

    if task.assessment:
        lines.extend([
            "",
            "## 6. 复现总结与严格价值判断",
            f"- **一句话复现结论**：{task.assessment.one_line_summary}",
            f"- **价值判定**：`{task.assessment.value_decision.value}`",
            f"- **统计支持**：{task.assessment.statistical_support}",
            f"- **批判性结论**：{task.assessment.critical_review}",
        ])

    return "\n".join(lines) + "\n"


def materialize_repro_bundle(task: PaperTask, task_dir: Path) -> PaperTask:
    """Write reproducibility.yaml, Dockerfile, REPRO_STEPS.md and src/run_repro.sh to disk."""
    repro_dir = task_dir / "repro_bundle"
    if task.campaign:
        repro_dir = task_dir / "campaigns" / task.campaign["run_id"] / "repro_bundle"
    src_dir = repro_dir / "src"
    src_dir.mkdir(parents=True, exist_ok=True)

    repro_yaml = build_reproducibility_yaml(task)
    dockerfile = build_dockerfile(task)
    steps_md = build_repro_steps_md(task)

    atomic_write_text(repro_dir / "reproducibility.yaml", repro_yaml)
    atomic_write_text(repro_dir / "Dockerfile", dockerfile)
    atomic_write_text(repro_dir / "REPRO_STEPS.md", steps_md)
    if not (repro_dir / "requirements.txt").exists():
        atomic_write_text(repro_dir / "requirements.txt", "torch>=2.4\ntransformers>=4.45\npeft>=0.13\npyyaml>=6.0\n")
    for source in (task_dir / "src").glob("experiment_*.py"):
        if not task.campaign or source.stem == "experiment_" + task.campaign["sha256"][:16]:
            shutil.copyfile(source, src_dir / source.name)
    settings = dict(task.adaptation.adapted_setting) if task.adaptation else {}
    if task.artifact.asset_receipt:
        settings["assets"] = task.artifact.asset_receipt["paths"]
    cmds = "\n".join(task.artifact.command_log) or "echo 'No recorded commands' >&2\nexit 1"
    atomic_write_text(src_dir / "run_repro.sh",
        "#!/usr/bin/env bash\nset -euo pipefail\nexport PAPER_REPRO_SETTINGS=" +
        shlex.quote(json.dumps(settings)) + "\n" + cmds + "\n")
    if task.campaign:
        generation = task.campaign.get("generation")
        if generation:
            atomic_write_text(repro_dir / "provenance.json", json.dumps(generation, ensure_ascii=False, indent=2))
            if generation["settings"]["profile"] == "mnist":
                shutil.copytree(task_dir / "data/mnist", repro_dir / "data/mnist", dirs_exist_ok=True)
        replay = Path(__file__).with_name("verify_replay.py").read_text(encoding="utf8")
        atomic_write_text(repro_dir / "expected.json", json.dumps(dict(
            sha256=task.campaign["sha256"], settings=settings, commands=task.artifact.command_log,
            metrics=[m.model_dump(mode="json") for m in task.metrics]), ensure_ascii=False, indent=2))
        atomic_write_text(repro_dir / "replay.py", replay)
    else:
        atomic_write_text(repro_dir / "replay.py",
        "import os, pathlib, subprocess\nos.chdir(pathlib.Path(__file__).resolve().parent)\n"
        f"os.environ['PAPER_REPRO_SETTINGS'] = {json.dumps(settings)!r}\n"
        f"commands = {task.artifact.command_log!r}\n"
        "if not commands: raise SystemExit('No recorded commands')\n"
        "for cmd in commands: subprocess.run(cmd, shell=True, check=True)\n")

    task.artifact.reproducibility_yaml = repro_yaml
    task.artifact.dockerfile = dockerfile
    task.artifact.repro_steps_md = steps_md
    task.artifact.source_dir = str(repro_dir)
    return task
