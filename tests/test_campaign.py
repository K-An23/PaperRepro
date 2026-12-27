import json
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from paper_repro.server import create_legacy_app as create_app
from paper_repro.schemas import ResourceProfile

PLAN = dict(
    dataset="dataset",
    metric="loss",
    higher_is_better=False,
    seeds=[1, 2, 3, 4],
    arms=[
        dict(kind="main", variant="full", paper_value=5.0),
        dict(kind="ablation", variant="off", paper_value=5.0),
        dict(kind="diagnostic", variant="control", hypothesis="移除特征后损失增加"),
    ],
)
SCRIPT = """
import json, sys
name = sys.argv[2]
values = dict(full=[4,5,6,5], off=OFF, control=[8,10,9,11])
kind = dict(full='main',off='ablation',control='diagnostic')
row = dict(dataset='dataset', experiment_type=kind[name], variant_name=name, metric_name='loss',
           seeds=list(map(int,sys.argv[4:])),higher_is_better=False, repro_values=values[name])
print('PAPER_REPRO_METRIC:',json.dumps(row))
"""


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "paper_repro.orchestrator.probe_local_resources", lambda: ResourceProfile(hostname="local")
    )
    c = TestClient(create_app(tmp_path))
    t = c.post("/api/tasks", json=dict(title="test", requirement=dict(min_gpus=0, estimated_vram_gb=0))).json()
    base = "/api/tasks/" + t["task_id"]
    path = tmp_path / "example.py"
    path.write_text(SCRIPT.replace("OFF", "[4,5,6,5]"), encoding="utf8")
    return c, base, path


def prepare(c, base, path):
    params = {"script_path": str(path), "plan": PLAN}
    params["approval"] = c.post(base + "/preview", json=params).json()["approval"]
    return params


def test_gate_and_stale_preview(case):
    c, base, path = case
    params = prepare(*case)
    assert c.post(base + "/campaign", json=params).status_code == 403
    c.post(base + "/probe").raise_for_status()
    assert c.post(base + "/campaign", json=params).status_code == 400
    params = prepare(*case)
    path.write_text("raise Exception()", encoding="utf8")
    assert c.post(base + "/campaign", json=params).status_code == 400
    assert not c.get(base).json()["campaign"]
    for bad in (
        dict(seeds=[1, 1, 2]),
        dict(arms=[*PLAN["arms"], PLAN["arms"][0]]),
        dict(arms=[dict(PLAN["arms"][0], variant="a & b"), PLAN["arms"][1]]),
    ):
        assert c.post(base + "/preview", json=dict(params, plan=dict(PLAN, **bad))).status_code == 422


def test_control_replay_and_drift(case):
    c, base, path = case
    path.write_text(
        "# PAPER_REPRO_PLAN: " + json.dumps(PLAN) + "\n" + path.read_text(encoding="utf8"), encoding="utf8"
    )
    c.post(base + "/probe").raise_for_status()
    params = dict(script_path=str(path))
    params["approval"] = c.post(base + "/preview", json=params).json()["approval"]
    task = c.post(base + "/campaign", json=params).json()
    assert task["stage"] == "completed" and not task["in_kb"]
    assert len(task["metrics"]) == 3 and task["ablation_audit"]["suspicious_discrepancy"]
    assert "主实验占优" in task["ablation_audit"]["root_cause_finding"]
    assert not task["assessment"]["recommended_for_kb"]
    bundle = Path(task["artifact"]["source_dir"])

    def replay():
        return subprocess.run([sys.executable, str(bundle / "replay.py")], capture_output=True)

    assert b"REPLAY VERIFIED 3" in replay().stdout
    spec = bundle / "expected.json"
    info = json.loads(spec.read_text(encoding="utf8"))
    info["metrics"][0]["repro_values"][0] = 0
    spec.write_text(json.dumps(info), encoding="utf8")
    assert b"Result drift" in replay().stderr
    next((bundle / "src").glob("*.py")).write_bytes(b"")
    assert b"digest changed" in replay().stderr
    assert c.post(base + "/evaluate", json={"metrics": task["metrics"]}).status_code == 400


@pytest.mark.parametrize("off,main", [("[8,10,9,11]", 5), ("[4,5,6,5]", 1)])
def test_skip_unnecessary_controls(case, off, main):
    c, base, path = case
    path.write_text(SCRIPT.replace("OFF", off), encoding="utf8")
    c.post(base + "/probe").raise_for_status()
    params = dict(
        script_path=str(path), plan=dict(PLAN, arms=[dict(PLAN["arms"][0], paper_value=main), *PLAN["arms"][1:]])
    )
    params["approval"] = c.post(base + "/preview", json=params).json()["approval"]
    task = c.post(base + "/campaign", json=params).json()
    assert task["stage"] == "completed" and len(task["metrics"]) == 2
    assert task["campaign"]["history"][-1]["status"] == "skipped"


@pytest.mark.parametrize(
    "fault",
    [
        "print('PAPER_REPRO_METRIC:',json.dumps(row))",
        "print('PAPER_REPRO_METRIC:',json.dumps(dict(row,seeds=[2,1,3,4])))",
        "pass",
    ],
)
def test_missing_duplicate_or_mismatched_result(case, fault):
    c, base, path = case
    c.post(base + "/probe").raise_for_status()
    source = path.read_text(encoding="utf8")
    path.write_text(
        source[: source.index("print(")]
        + "if name=='full': "
        + source[source.index("print(") :].strip()
        + "\nelse:\n    "
        + fault
        + ("\n    " + fault if "json.dumps(row)" in fault else ""),
        encoding="utf8",
    )
    task = c.post(base + "/campaign", json=prepare(*case)).json()
    assert task["stage"] == "failed" and not task["campaign"]["complete"]
    assert not task["assessment"] and not task["metrics_from_commands"]
    assert c.post(base + "/evaluate", json={}).status_code == 400
    assert c.post(base + "/kb", json={}).status_code == 400


def test_stop_at_boundary(case, monkeypatch):
    c, base, _ = case
    c.post(base + "/probe").raise_for_status()
    orch = c.app.state.orchestrator
    execute = orch.execute_command

    def request_stop(task_id, *args, **kwargs):
        current = orch.store.load(task_id).campaign["run_id"]
        assert c.post(base + "/campaign/old/stop").status_code == 400
        c.post(base + "/campaign/" + current + "/stop").raise_for_status()
        return execute(task_id, *args, **kwargs)

    monkeypatch.setattr(orch, "execute_command", request_stop)
    task = c.post(base + "/campaign", json=prepare(*case)).json()
    assert task["stage"] == "cancelled"
    assert len(task["metrics"]) == 1 and not task["assessment"]
    assert not task["campaign"]["complete"]
