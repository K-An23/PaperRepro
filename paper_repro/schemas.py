"""Core data schemas for PaperRepro."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TaskStage(str, Enum):
    INTAKE = "intake"
    RESOURCE_CHECK = "resource_check"
    AWAITING_ADAPTATION_APPROVAL = "awaiting_adaptation_approval"
    PLANNING = "planning"
    RUNNING_MAIN = "running_main"
    RUNNING_ABLATION = "running_ablation"
    RUNNING_DIAGNOSTIC = "running_diagnostic"
    AWAITING_EVALUATION = "awaiting_evaluation"
    EVALUATING = "evaluating"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ComparisonVerdict(str, Enum):
    SURPASSED = "surpassed"      # 超越论文结果
    MATCHED = "matched"          # 持平论文结果
    BELOW = "below"              # 不如论文结果
    INCONCLUSIVE = "inconclusive"


class ValueDecision(str, Enum):
    VALUABLE = "valuable"            # 有价值，建议纳入知识库
    CONDITIONAL = "conditional"      # 有条件价值（需注意适用边界）
    NOT_VALUABLE = "not_valuable"    # 经不起推敲 / 否决，不建议入库


class SSHConfig(BaseModel):
    host: str = ""
    port: int | None = Field(default=22, ge=1, le=65535)
    user: str = "root"
    key_path: str = ""
    password: str = Field(default="", exclude=True)  # Optional; prefer key auth when available
    remote_workdir: str = "~/paper_repro_runs"
    python_bin: str = "python"
    conda_env: str = ""


class GPUInfo(BaseModel):
    index: int = 0
    name: str = "Unknown"
    memory_total_mb: int = 0
    memory_free_mb: int = 0
    utilization_pct: int = 0


class ResourceProfile(BaseModel):
    target: Literal["local", "ssh"] = "local"
    hostname: str = ""
    os_info: str = ""
    cpu_count: int = 0
    ram_total_gb: float = 0.0
    disk_free_gb: float = 0.0
    cuda_version: str = ""
    python_version: str = ""
    torch_version: str = ""
    gpus: list[GPUInfo] = Field(default_factory=list)
    probed_at: str = Field(default_factory=utc_now_iso)
    raw_output: str = ""

    @property
    def total_vram_gb(self) -> float:
        return round(sum(g.memory_total_mb for g in self.gpus) / 1024.0, 2)

    @property
    def max_single_gpu_vram_gb(self) -> float:
        if not self.gpus:
            return 0.0
        return round(max(g.memory_total_mb for g in self.gpus) / 1024.0, 2)


class PaperResourceRequirement(BaseModel):
    estimated_vram_gb: float = Field(default=24.0, ge=0)
    min_gpus: int = Field(default=1, ge=0)
    estimated_hours_full: float = 4.0
    base_model: str = ""
    dataset_name: str = ""
    notes: str = ""


class AdaptationProposal(BaseModel):
    needed: bool = False
    reason: str = ""
    original_setting: dict[str, Any] = Field(default_factory=dict)
    adapted_setting: dict[str, Any] = Field(default_factory=dict)
    conclusion_impact_analysis: str = ""
    estimated_vram_gb: float = 0.0
    estimated_minutes: float = 0.0
    approved: bool | None = None
    user_note: str = ""
    decided_at: str | None = None


class MetricRecord(BaseModel):
    model_config = {"allow_inf_nan": False}
    dataset: str = ""
    seeds: list[int] = Field(default_factory=list)
    experiment_type: Literal["main", "ablation", "diagnostic"] = "main"
    variant_name: str
    metric_name: str
    higher_is_better: bool = True
    paper_value: float | None = None
    repro_values: list[float] = Field(default_factory=list)  # multi-seed values
    repro_mean: float | None = None
    repro_std: float | None = None
    delta: float | None = None           # repro_mean - paper_value (signed)
    delta_pct: float | None = None       # relative % aligned with direction
    p_value: float | None = None         # statistical significance vs baseline/paper
    ci_low: float | None = None
    ci_high: float | None = None
    status: ComparisonVerdict = ComparisonVerdict.INCONCLUSIVE
    notes: str = ""


class AblationAudit(BaseModel):
    main_strong: bool = False
    ablation_consistent: bool = True
    suspicious_discrepancy: bool = False
    diagnosis: str = ""
    extra_ablations_proposed: list[str] = Field(default_factory=list)
    extra_ablations_executed: list[str] = Field(default_factory=list)
    root_cause_finding: str = ""


class BugFixRecord(BaseModel):
    file_path: str
    issue: str
    fix_summary: str
    logic_preserved: bool = True


class ValueAssessment(BaseModel):
    comparison_verdict: ComparisonVerdict = ComparisonVerdict.INCONCLUSIVE
    one_line_summary: str = ""  # 一句话概括：超越 / 持平 / 不如
    value_decision: ValueDecision = ValueDecision.CONDITIONAL
    statistical_support: str = ""
    solves_claimed_problem: bool | None = None
    critical_review: str = ""  # 严格、不谦虚的批判性评判
    recommended_for_kb: bool = False
    caveats: list[str] = Field(default_factory=list)


SourceBasis = Literal["official_code", "paper_from_scratch", "hybrid"]


class ReproArtifact(BaseModel):
    seeds: list[int] = Field(default_factory=list)
    source_basis: SourceBasis = "paper_from_scratch"
    code_repo_url: str = ""
    code_commit: str = ""
    code_vs_paper_diffs: list[str] = Field(default_factory=list)
    bug_fixes: list[BugFixRecord] = Field(default_factory=list)
    repro_steps_md: str = ""
    dockerfile: str = ""
    reproducibility_yaml: str = ""
    source_dir: str = ""
    command_log: list[str] = Field(default_factory=list)
    asset_manifest: dict[str, Any] | None = None
    asset_receipt: dict[str, Any] | None = None


class PaperTask(BaseModel):
    task_id: str
    title: str
    arxiv_id: str = ""
    pdf_path: str = ""
    repo_url: str = ""
    task_overview: str = ""
    claimed_insight: str = ""
    stage: TaskStage = TaskStage.INTAKE
    execution_target: Literal["local", "ssh"] = "local"
    ssh_config: SSHConfig | None = None
    resource_profile: ResourceProfile | None = None
    requirement: PaperResourceRequirement = Field(default_factory=PaperResourceRequirement)
    adaptation: AdaptationProposal | None = None
    metrics: list[MetricRecord] = Field(default_factory=list)
    ablation_audit: AblationAudit | None = None
    assessment: ValueAssessment | None = None
    artifact: ReproArtifact = Field(default_factory=ReproArtifact)
    suggested_categories: list[str] = Field(default_factory=list)
    in_kb: bool = False
    is_demo: bool = False
    campaign: dict[str, Any] | None = None
    draft: dict[str, Any] | None = None
    codex_review: dict[str, Any] | None = None
    asset_manifest: dict[str, Any] | None = None
    asset_receipt: dict[str, Any] | None = None
    metrics_from_commands: bool = False
    evaluated_from_run: bool = False
    assessment_version: int = 0
    kb_entry_id: str | None = None
    logs: list[str] = Field(default_factory=list)
    error: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class KBEntry(BaseModel):
    verified: bool = False
    entry_id: str
    task_id: str
    title: str
    arxiv_id: str = ""
    repo_url: str = ""
    categories: list[str] = Field(default_factory=list)  # Multi-label, NO "other"
    rsi_modules: list[str] = Field(default_factory=list) # data/model/optimizer/algorithm/metric/analyzer
    task_overview: str = ""
    core_insight: str = ""
    one_line_repro_summary: str = ""
    comparison_verdict: ComparisonVerdict = ComparisonVerdict.INCONCLUSIVE
    value_decision: ValueDecision = ValueDecision.VALUABLE
    statistical_evidence: str = ""
    applicability_conditions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    repro_code_dir: str = ""
    dockerfile_path: str = ""
    repro_steps_path: str = ""
    key_metrics: list[dict[str, Any]] = Field(default_factory=list)
    added_at: str = Field(default_factory=utc_now_iso)
