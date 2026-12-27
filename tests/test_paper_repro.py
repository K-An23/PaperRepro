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
from paper_repro.server import create_legacy_app as create_app


def test_classifier_never_returns_other() -> None:
    cats, mods = classify_paper(
        "A Novel Gradient Orthogonalization Method for LLM", "improves convergence", "muon-like optimizer"
    )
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
            MetricRecord(
                experiment_type="main",
                variant_name="Proposed",
                metric_name="F1",
                paper_value=80.0,
                repro_values=[80.2, 80.1, 80.3],
            ),
            MetricRecord(
                experiment_type="ablation",
                variant_name="w/o Magic",
                metric_name="F1",
                paper_value=75.0,
                repro_values=[80.0, 80.1, 79.9],
            ),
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
            MetricRecord(
                experiment_type="main",
                variant_name="DoRA",
                metric_name="Acc",
                paper_value=81.0,
                repro_values=[82.3, 82.1, 82.5],
            ),
            MetricRecord(
                experiment_type="ablation",
                variant_name="w/o Mag",
                metric_name="Acc",
                paper_value=78.5,
                repro_values=[78.4, 78.6, 78.2],
            ),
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
    # Manually submitted metrics can be archived, never distributed as a verified run.
    assert entry["verified"] is False
    assert rsi_export["entries"] == []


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


def test_statistics_and_missing_evidence(tmp_path):
    from paper_repro.analyzer import compute_metric_stats

    m = MetricRecord(variant_name="proposed", metric_name="F1", paper_value=80, repro_values=[80.75, 81.75, 82.75])
    assert compute_metric_stats(m).p_value == pytest.approx(0.09378311)
    m.repro_values = [80]
    assert compute_metric_stats(m).p_value is None and m.ci_high is None
    orch = PaperReproOrchestrator(tmp_path)
    tid = orch.create_task("Test").task_id
    for metrics in ([m], [m, m.model_copy(update={"experiment_type": "ablation", "repro_values": [70]})]):
        result = orch.record_metrics_and_evaluate(tid, metrics)
        assert result.assessment.value_decision == ValueDecision.CONDITIONAL
        assert result.assessment.solves_claimed_problem is None
    with pytest.raises(ValueError):
        orch.record_metrics_and_evaluate(tid, [])


def test_probe_and_verified_export(tmp_path):
    from paper_repro.resource import evaluate_resource_fit

    gpu = GPUInfo(index=0, name="test", memory_total_mb=24564, memory_free_mb=0)
    assert evaluate_resource_fit(
        ResourceProfile(gpus=[gpu]), PaperResourceRequirement(estimated_vram_gb=16)
    ).needed
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/health", headers={"origin": "https://unrelated.invalid"}).status_code == 403
    t = client.post(
        "/api/tasks", json={"title": "LoRA experiment", "requirement": {"min_gpus": 0, "estimated_vram_gb": 0}}
    ).json()
    route = "/api/tasks/" + t["task_id"]
    assert client.post(route + "/execute", json={"command": "echo test"}).status_code == 403
    assert client.post(route + "/kb", json={}).status_code == 400
    client.post(route + "/probe").raise_for_status()
    script = tmp_path / "experiment.py"
    rows = [
        dict(
            experiment_type=kind,
            variant_name=kind,
            metric_name="F1",
            paper_value=score,
            seeds=[7, 9, 5],
            repro_values=values,
        )
        for kind, score, values in [("main", 80, [80, 81, 79]), ("ablation", 70, [70, 69, 69])]
    ]
    script.write_text(
        "for m in " + repr(rows) + ":\n import json\n print('PAPER_REPRO_METRIC:',json.dumps(m))", encoding="utf8"
    )
    x = client.post(route + "/execute", json={"command": "python {script}", "script_path": str(script)}).json()
    assert x["stage"] == "awaiting_evaluation", x
    y = client.post(route + "/evaluate", json={}).json()
    assert y["assessment"]["recommended_for_kb"]
    assert list(Path(y["artifact"]["source_dir"], "src").glob("experiment*.py"))
    bad = client.post("/api/kb/batch", json={"task_ids": [t["task_id"], "missing"]})
    assert bad.status_code == 404 and client.get("/api/kb").json()["total_entries"] == 0
    entry = client.post(route + "/kb", json={}).json()["entry"]
    export = tmp_path / "kb" / "rsi_export.json"
    assert json.loads(export.read_text("utf8"))["entries"][0]["verified"]
    failed = client.post(route + "/execute", json={"command": "echo PAPER_REPRO_METRIC: BROKEN"}).json()
    assert failed["stage"] == "failed"
    assert json.loads(export.read_text("utf8"))["entries"] == []
    assert client.delete("/api/kb/" + entry["entry_id"]).status_code == 200
    assert not client.get(route).json()["in_kb"]


def test_demo_never_exported(tmp_path):
    client = TestClient(create_app(tmp_path))
    tasks = client.post("/api/demo/load").json()["tasks"]
    client.post("/api/kb/batch", json={"task_ids": [t["task_id"] for t in tasks]}).raise_for_status()
    assert not json.loads((tmp_path / "kb/rsi_export.json").read_text("utf8"))["entries"]


def test_paired_seed_order_and_mismatch(tmp_path):
    orch = PaperReproOrchestrator(tmp_path)
    tid = orch.create_task("paired").task_id
    main = MetricRecord(
        metric_name="Acc", variant_name="main", seeds=[10, 20, 30], repro_values=[70, 80, 90], paper_value=80
    )
    ab = MetricRecord(
        metric_name="Acc",
        variant_name="without",
        experiment_type="ablation",
        seeds=[30, 10, 20],
        repro_values=[80, 60, 71],
        paper_value=70,
    )
    assert orch.record_metrics_and_evaluate(tid, [main, ab]).ablation_audit.ablation_consistent
    ab.seeds = [40, 10, 20]
    assert not orch.record_metrics_and_evaluate(tid, [main, ab]).ablation_audit.ablation_consistent
