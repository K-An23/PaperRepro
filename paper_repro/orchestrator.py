"""End-to-end PaperRepro orchestrator (resource check -> adaptation approval -> run -> audit -> verdict -> bundle)."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from .analyzer import audit_ablations, compute_metric_stats, evaluate_paper_value, extract_pdf_excerpt
from .classifier import classify_paper
from .kb import ReproductionKB
from .repro_pack import materialize_repro_bundle
from .resource import evaluate_resource_fit, probe_local_resources, probe_ssh_resources
from .schemas import (
    BugFixRecord,
    MetricRecord,
    PaperResourceRequirement,
    PaperTask,
    SSHConfig,
    TaskStage,
    utc_now_iso,
)
from .ssh_runner import SSHRunner, run_local
from .state import TaskStore


class PaperReproOrchestrator:
    def __init__(self, workspace: Path | None = None) -> None:
        self.store = TaskStore(workspace)
        self.kb = ReproductionKB(self.store.workspace)
        self._active_threads: dict[str, threading.Thread] = {}

    def create_task(
        self,
        title: str,
        arxiv_id: str = "",
        pdf_path: str = "",
        repo_url: str = "",
        task_overview: str = "",
        claimed_insight: str = "",
        execution_target: str = "local",
        ssh_config: SSHConfig | None = None,
        requirement: PaperResourceRequirement | None = None,
        initial_metrics: list[MetricRecord] | None = None,
    ) -> PaperTask:
        task_id = self.store.new_task_id(title)
        excerpt = extract_pdf_excerpt(pdf_path) if pdf_path else ""
        if not task_overview and excerpt:
            task_overview = excerpt[:360].replace("\n", " ").strip() + "..."

        cats, _ = classify_paper(title=title, overview=task_overview, insight=claimed_insight)
        task = PaperTask(
            task_id=task_id,
            title=title,
            arxiv_id=arxiv_id,
            pdf_path=pdf_path,
            repo_url=repo_url,
            task_overview=task_overview,
            claimed_insight=claimed_insight,
            stage=TaskStage.INTAKE,
            execution_target="ssh" if execution_target == "ssh" else "local",
            ssh_config=ssh_config,
            requirement=requirement or PaperResourceRequirement(),
            metrics=initial_metrics or [],
            suggested_categories=cats,
        )
        task.artifact.source_basis = "official_code" if repo_url else "paper_from_scratch"
        task.logs.append(f"[INTAKE] 创建复现任务《{title}》，依据模式：{task.artifact.source_basis}")
        return self.store.save(task)

    def probe_and_check_resources(self, task_id: str) -> PaperTask:
        """Step 1: Probe hardware & check whether full paper reproduction fits."""
        task = self.store.append_log(task_id, "开始探查目标机器硬件与显存资源...", TaskStage.RESOURCE_CHECK)
        try:
            if task.execution_target == "ssh" and task.ssh_config and task.ssh_config.host:
                profile = probe_ssh_resources(task.ssh_config)
            else:
                profile = probe_local_resources()
            task.resource_profile = profile
            proposal = evaluate_resource_fit(profile, task.requirement)
            task.adaptation = proposal
            gpu_summary = (
                ", ".join(f"{g.name}({g.memory_total_mb}MB)" for g in profile.gpus)
                if profile.gpus
                else "无可用 GPU"
            )
            task.logs.append(
                f"[RESOURCE] 目标={profile.target}({profile.hostname}) | GPU={gpu_summary} | "
                f"需要={task.requirement.estimated_vram_gb}GB | 需降配={proposal.needed}"
            )
            if proposal.needed:
                task.stage = TaskStage.AWAITING_ADAPTATION_APPROVAL
                task.logs.append(
                    f"[GATE] 资源不足以完整复现，已生成适配方案（预计 {proposal.estimated_vram_gb}GB / {proposal.estimated_minutes} 分钟），等待用户确认。"
                )
            else:
                task.stage = TaskStage.PLANNING
                task.logs.append("[RESOURCE] 硬件资源满足论文原设，已就绪可执行复现。")
            return self.store.save(task)
        except Exception as exc:
            task.stage = TaskStage.FAILED
            task.error = f"资源探查失败: {exc}"
            task.logs.append(f"[ERROR] {task.error}")
            return self.store.save(task)

    def decide_adaptation(
        self,
        task_id: str,
        approved: bool,
        user_note: str = "",
        custom_adapted_setting: dict[str, Any] | None = None,
    ) -> PaperTask:
        task = self.store.load(task_id)
        if not task.adaptation:
            raise ValueError("当前任务没有待审批的资源适配方案。")
        task.adaptation.approved = approved
        task.adaptation.user_note = user_note
        task.adaptation.decided_at = utc_now_iso()
        if custom_adapted_setting:
            task.adaptation.adapted_setting.update(custom_adapted_setting)
        if approved:
            task.stage = TaskStage.PLANNING
            task.logs.append(f"[APPROVED] 用户同意适配方案，准备执行复现。备注：{user_note or '无'}")
        else:
            task.stage = TaskStage.CANCELLED
            task.logs.append(f"[REJECTED] 用户拒绝适配方案，任务暂停/取消。备注：{user_note or '无'}")
        return self.store.save(task)

    def execute_command(
        self,
        task_id: str,
        command: str,
        stage: TaskStage = TaskStage.RUNNING_MAIN,
        timeout_sec: int = 1800,
    ) -> PaperTask:
        """Execute a real reproduction command on local or SSH host and parse JSON metrics if emitted."""
        task = self.store.load(task_id)
        if task.adaptation and task.adaptation.needed and not task.adaptation.approved:
            raise PermissionError("当前任务存在未获用户批准的资源适配方案，禁止擅自运行。")

        task.stage = stage
        task.artifact.command_log.append(command)
        task.logs.append(f"[EXEC:{stage.value}] $ {command}")
        self.store.save(task)

        def _on_line(line: str) -> None:
            t = self.store.load(task_id)
            t.logs.append(line)
            # Parse structured metric lines: PAPER_REPRO_METRIC: {...json...}
            if "PAPER_REPRO_METRIC:" in line:
                raw = line.split("PAPER_REPRO_METRIC:", 1)[1].strip()
                try:
                    rec = MetricRecord.model_validate(json.loads(raw))
                    t.metrics.append(compute_metric_stats(rec))
                except Exception:
                    pass
            self.store.save(t)

        if task.execution_target == "ssh" and task.ssh_config and task.ssh_config.host:
            runner = SSHRunner(task.ssh_config)
            res = runner.run(command, timeout_sec=timeout_sec, on_line=_on_line)
        else:
            res = run_local(command, cwd=self.store.task_dir(task_id), timeout_sec=timeout_sec, on_line=_on_line)

        task = self.store.load(task_id)
        if res.returncode != 0:
            task.stage = TaskStage.FAILED
            task.error = f"命令退出码 {res.returncode}: {(res.stderr or res.stdout)[-400:]}"
            task.logs.append(f"[ERROR] {task.error}")
        else:
            task.logs.append(f"[DONE:{stage.value}] 命令执行成功 (exit=0)。")
        return self.store.save(task)

    def record_metrics_and_evaluate(
        self,
        task_id: str,
        metrics: list[MetricRecord],
        bug_fixes: list[BugFixRecord] | None = None,
        code_vs_paper_diffs: list[str] | None = None,
    ) -> PaperTask:
        """Ingest reproduction metrics (main + ablation + diagnostic), audit ablations, judge value, and pack bundle."""
        task = self.store.load(task_id)
        task.stage = TaskStage.EVALUATING
        task.metrics = [compute_metric_stats(m) for m in metrics]
        if bug_fixes:
            task.artifact.bug_fixes.extend(bug_fixes)
        if code_vs_paper_diffs:
            task.artifact.code_vs_paper_diffs.extend(code_vs_paper_diffs)

        ablation_audit = audit_ablations(task.metrics)
        assessment = evaluate_paper_value(task.title, task.metrics, ablation_audit)

        task.ablation_audit = ablation_audit
        task.assessment = assessment

        metrics_text = " ".join(f"{m.variant_name} {m.metric_name}" for m in task.metrics)
        cats, _ = classify_paper(task.title, task.task_overview, task.claimed_insight, metrics_text)
        task.suggested_categories = cats

        if ablation_audit.suspicious_discrepancy and not ablation_audit.extra_ablations_executed:
            task.logs.append("[AUDIT] 检测到主实验良好但消融异常，已自动生成补充诊断消融建议。")

        task.stage = TaskStage.COMPLETED
        task = materialize_repro_bundle(task, self.store.task_dir(task_id))
        task.logs.append(
            f"[VERDICT] {assessment.one_line_summary} | 价值判定={assessment.value_decision.value} | "
            f"推荐入库={assessment.recommended_for_kb}"
        )
        return self.store.save(task)

    def ingest_to_kb(self, task_id: str, categories: list[str] | None = None) -> tuple[PaperTask, dict]:
        """Explicit user action: add a single paper to the KB."""
        task = self.store.load(task_id)
        entry = self.kb.ingest_task(task, override_categories=categories)
        task.in_kb = True
        task.kb_entry_id = entry.entry_id
        task.suggested_categories = entry.categories
        task.logs.append(f"[KB] 用户已确认纳入知识库 (entry_id={entry.entry_id}, categories={entry.categories})")
        self.store.save(task)
        return task, entry.model_dump(mode="json")

    def batch_ingest_to_kb(self, task_ids: list[str]) -> list[dict]:
        """Explicit user action: batch add selected papers to the KB."""
        results: list[dict] = []
        for tid in task_ids:
            _, entry = self.ingest_to_kb(tid)
            results.append(entry)
        return results

    def seed_demo_tasks_if_empty(self) -> None:
        """Optionally create a transparent sample task only when explicitly requested via API."""
        pass
