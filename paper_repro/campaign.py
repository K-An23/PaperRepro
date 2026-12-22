"""Plan and check a bounded main experiment, ablations and conditional controls."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .schemas import MetricRecord


class Arm(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    variant: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")
    kind: Literal["main", "ablation", "diagnostic"]
    paper_value: float | None = None
    hypothesis: str = Field(default="", max_length=500)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    dataset: str = Field(min_length=1, max_length=200)
    metric: str = Field(min_length=1, max_length=100)
    higher_is_better: bool = True
    allow_missing_references: bool = False
    seeds: list[int] = Field(min_length=3, max_length=100)
    arms: list[Arm] = Field(min_length=2, max_length=24)
    timeout_sec: int = Field(default=1800, ge=1, le=86400)

    @model_validator(mode="after")
    def validate_experiments(self):
        if len(set(self.seeds)) != len(self.seeds) or any(not 0 <= s < 2**32 for s in self.seeds):
            raise ValueError("请提供不重复的 32 位非负种子")
        if len({a.variant for a in self.arms}) != len(self.arms):
            raise ValueError("实验名重复")
        kinds = [a.kind for a in self.arms]
        if kinds.count("main") != 1 or "ablation" not in kinds:
            raise ValueError("需要一项主实验和至少一项消融")
        for a in self.arms:
            if a.kind == "diagnostic" and not a.hypothesis.strip():
                raise ValueError("请注明补充实验要检验的假设")
            if a.kind != "diagnostic" and a.paper_value is None and not self.allow_missing_references:
                raise ValueError("请填写主实验与消融的论文参考值")
        return self

    def ordered(self):
        return sorted(self.arms, key=lambda a: ("main", "ablation", "diagnostic").index(a.kind))

    def command(self, arm):
        return f"python {{script}} --variant {arm.variant} --seeds " + " ".join(map(str, self.seeds))

    def verify(self, arm: Arm, rows: list[MetricRecord]):
        if len(rows) != 1:
            raise ValueError(f"{arm.variant} 需要且仅允许一条指标，实际 {len(rows)} 条")
        row = rows[0]
        if (
            (row.dataset, row.metric_name, row.higher_is_better)
            != (self.dataset, self.metric, self.higher_is_better)
            or (row.variant_name, row.experiment_type) != (arm.variant, arm.kind)
            or (row.paper_value is not None and row.paper_value != arm.paper_value)
            or row.seeds != self.seeds
            or len(row.repro_values) != len(self.seeds)
        ):
            raise ValueError(f"{arm.variant} 输出与清单不一致，请检查实验身份、指标、参考值和种子顺序")
        row.paper_value = arm.paper_value
        row.notes = arm.hypothesis


class CampaignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    script_path: str
    plan: Plan | None = None
    approval: str = ""

    def prepare(self, task):
        file = Path(self.script_path)
        if file.suffix.lower() != ".py" or not file.is_file():
            raise ValueError("请填写本机可读的 Python 脚本路径")
        content = file.read_bytes()
        plan = self.plan
        if not plan:
            prefix = "# PAPER_REPRO_PLAN:"
            header = next((s for s in content.decode("utf-8-sig").splitlines() if s.startswith(prefix)), None)
            if not header:
                raise ValueError("请提供 JSON 清单或在脚本中添加 # PAPER_REPRO_PLAN: 声明")
            plan = Plan.model_validate_json(header[len(prefix) :])
        info = dict(
            script_path=str(file.resolve()),
            sha256=hashlib.sha256(content).hexdigest(),
            plan=plan.model_dump(),
            steps=[dict(kind=a.kind, command=plan.command(a)) for a in plan.ordered()],
        )
        payload = json.dumps([task.task_id, task.updated_at, info], sort_keys=True)
        info["approval"] = hashlib.sha256(payload.encode()).hexdigest()
        return plan, info
