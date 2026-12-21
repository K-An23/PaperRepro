"""End-to-end tests for PaperRepro core engine, ablation audit, KB, and API."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from paper_repro.classifier import classify_paper
from paper_repro.orchestrator import PaperReproOrchestrator
from paper_repro.schemas import (
    ComparisonVerdict,
    GPUInfo,
    MetricRecord,
    PaperResourceRequirement,
    ResourceProfile,
    ValueDecision,
)
from paper_repro.server import create_app


def test_classifier_never_returns_other() -> None:
    cats, mods = classify_paper("A Novel Gradient Orthogonalization Method for LLM", "improves convergence", "muon-like optimizer")
    assert cats
    assert all("other" not in c.lower() for c in cats)
    assert "optimizer" in mods

    # Even with vague text, must still land in a concrete actionable category
    cats2, mods2 = classify_paper("Untitled Mystery Paper", "", "")
    assert cats2 and all("other" not in c.lower() for c in cats2)
    assert mods2


def test_resource_gate_blocks_execution_until_approved(tmp_path: Path) -> None:
    orch = PaperReproOrchestrator(workspace=tmp_path)
    t = orch.create_task(
        title="Big 70B Paper",
        requirement=PaperResourceRequirement(estimated_vram_gb=160.0, min_gpus=4, estimated_hours_full=8.0),
    )
    t = orch.probe_and_check_resources(t.task_id)
    assert t.adaptation is not None and t.adaptation.needed is True
    assert t.adaptation.approved is None

    with pytest.raises(PermissionError):
        orch.execute_command(t.task_id, "echo should_fail")

    t = orch.decide_adaptation(t.task_id, approved=True, user_note="ok")
    assert t.adaptation.approved is True
    t = orch.execute_command(t.task_id, "echo hello_repro")
    assert any("hello_repro" in line for line in t.logs)


def test_ablation_discrepancy_strictly_rejected(tmp_path: Path) -> None:
    orch = PaperReproOrchestrator(workspace=tmp_path)
    t = orch.create_task(title="Suspicious Ablation Paper", claimed_insight="magic weight")
    t = orch.record_metrics_and_evaluate(
        t.task_id,
        metrics=[
            MetricRecord(experiment_type="main", variant_name="Proposed", metric_name="F1", paper_value=80.0, repro_values=[80.2, 80.1, 80.3]),
            MetricRecord(experiment_type="ablation", variant_name="w/o Magic", metric_name="F1", paper_value=75.0, repro_values=[80.0, 80.1, 79.9]),
        ],
    )
    assert t.ablation_audit is not None
    assert t.ablation_audit.suspicious_discrepancy is True
    assert len(t.ablation_audit.extra_ablations_proposed) >= 2
    assert t.assessment is not None
    assert t.assessment.value_decision == ValueDecision.NOT_VALUABLE
    assert t.assessment.recommended_for_kb is False


def test_surpassed_and_kb_ingest_and_bundle(tmp_path: Path) -> None:
    orch = PaperReproOrchestrator(workspace=tmp_path)
    t = orch.create_task(
        title="DoRA: Weight-Decomposed Low-Rank Adaptation",
        repo_url="https://github.com/NVlabs/DoRA",
        claimed_insight="Decompose magnitude and direction for PEFT.",
    )
    t = orch.record_metrics_and_evaluate(
        t.task_id,
        metrics=[
            MetricRecord(experiment_type="main", variant_name="DoRA", metric_name="Acc", paper_value=81.0, repro_values=[82.3, 82.1, 82.5]),
            MetricRecord(experiment_type="ablation", variant_name="w/o Mag", metric_name="Acc", paper_value=78.5, repro_values=[78.4, 78.6, 78.2]),
        ],
    )
    assert t.assessment is not None
    assert t.assessment.comparison_verdict == ComparisonVerdict.SURPASSED
    assert t.assessment.value_decision == ValueDecision.VALUABLE
    assert "超越" in t.assessment.one_line_summary
    assert Path(t.artifact.source_dir, "Dockerfile").is_file()
    assert Path(t.artifact.source_dir, "reproducibility.yaml").is_file()
    assert Path(t.artifact.source_dir, "REPRO_STEPS.md").is_file()

    # Paper is NOT in KB until user explicitly ingests it
    assert t.in_kb is False
    assert orch.kb.list_entries() == []

    t2, entry = orch.ingest_to_kb(t.task_id)
    assert t2.in_kb is True
    assert "model/peft-and-adapters" in entry["categories"]
    assert orch.kb.rsi_export_path.is_file()
    rsi_export = json.loads(orch.kb.rsi_export_path.read_text(encoding="utf-8"))
    assert len(rsi_export["entries"]) == 1


def test_fastapi_endpoints_end_to_end(tmp_path: Path) -> None:
    app = create_app(workspace=tmp_path)
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200

    res = client.post("/api/demo/load")
    assert res.status_code == 200
    assert res.json()["loaded"] == 3

    tasks = client.get("/api/tasks").json()
    assert len(tasks) == 3

    # Batch ingest 2 tasks into KB
    ids = [tasks[0]["task_id"], tasks[1]["task_id"]]
    batch = client.post("/api/kb/batch", json={"task_ids": ids})
    assert batch.status_code == 200
    assert batch.json()["count"] == 2

    kb = client.get("/api/kb").json()
    assert kb["total_entries"] == 2
