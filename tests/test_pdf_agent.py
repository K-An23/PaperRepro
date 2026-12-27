from io import BytesIO

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject
import pytest

from paper_repro import pdf_agent as agent
from paper_repro.server import create_legacy_app as create_app


def pdf(header=()):
    out = BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(500, 500)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 9 Tf 10 420 Td " + b"".join(b"("+line+b") Tj 0 -15 Td " for line in header) + b"(" + b"MNIST training accuracy baseline 81 main 90. " * 4 + b") Tj ET"
    )
    page[NameObject("/Contents")] = stream
    writer.write(out)
    return out.getvalue()


def result():
    return dict(
        summary="MNIST",
        assumptions=["test"],
        evidence_pages=[1],
        plan=dict(
            dataset="MNIST",
            metric="accuracy",
            arms=[dict(kind="main", variant="full", paper_value=90), dict(kind="ablation", variant="off")],
        ),
        settings=dict(profile="mnist", steps=200, batch_size=60, binary=True),
        source="def build_model(variant): return None\ndef build_optimizer(model): return None\ndef loss_fn(x,y): return x",
    )


def test_upload_preview_no_execution(tmp_path, monkeypatch):
    client = TestClient(create_app(tmp_path))
    assert client.post("/api/uploads/pdf", content=b"invalid").status_code == 400
    upload = client.post("/api/uploads/pdf", content=pdf()).json()
    assert upload["pages"] == 1
    task = client.post("/api/tasks", json=dict(title="trial", pdf_path=upload["pdf_path"])).json()
    url = "/api/tasks/" + task["task_id"]
    assert client.post(url + "/generate", json={"pages": [2]}).status_code == 400
    calls = []

    def fake(system, inputs, limit):
        assert "pdf_path" not in inputs and len(inputs["pages"]) == 1
        calls.append(1)
        value = result()
        if len(calls) == 1:
            value["source"] = "import os\n" + value["source"]
        return value, dict(model="test", tokens=42)

    monkeypatch.setattr(agent, "request_json", fake)
    draft = client.post(url + "/generate", json={"pages": [1]}).json()
    assert len(calls) == 2 and len(draft["calls"]) == 2
    assert "def build_model" in client.get(url + "/source").json()["source"]
    assert not client.get(url).json()["metrics"]
    params = dict(script_path=draft["script_path"], plan=draft["plan"])
    preview = client.post(url + "/preview", json=params).json()
    assert preview["sha256"] == draft["sha256"]
    assert client.post(url + "/campaign", json=dict(params, approval=preview["approval"])).status_code == 403


@pytest.mark.parametrize(
    "issue", ["page", "reference", "import", "top_level", "shell", "metric", "wrong_dataset"]
)
def test_invalid_generation(issue):
    value = result()
    if issue == "page":
        value["evidence_pages"] = [2]
    elif issue == "reference":
        value["plan"]["arms"][0]["paper_value"] = 92
    elif issue == "import":
        value["source"] = "import subprocess\n" + value["source"]
    elif issue == "top_level":
        value["source"] += "\nprint(42)"
    elif issue == "shell":
        value["source"] += "\ndef f(): return eval('2')"
    elif issue == "metric":
        value["source"] += "\ndef f(): return 'PAPER_REPRO_METRIC:'"
    else:
        value["plan"]["dataset"] = "Other"
    with pytest.raises(ValueError):
        agent.validate(value, {1: "MNIST 90"}, [1, 2, 3])


def test_custom_and_missing_references():
    value = result()
    value["settings"]["profile"] = "custom"
    value["plan"]["dataset"] = "other"
    value["source"] = "def run_experiment(variant,seed,data_dir,device):\n    return float(seed)"
    draft = agent.validate(value, {1: "other 90"}, [1, 2, 3])
    assert draft.plan.arms[1].paper_value is None
    with pytest.raises(RuntimeError):
        agent.validate({"blocked": "缺少数据定义"}, {1: "test"}, [1, 2, 3])


def test_explicit_zero_momentum_graph_capture():
    value = result()
    value["source"] = value["source"].replace(
        "def build_optimizer(model): return None",
        "def build_optimizer(model): return torch.optim.SGD(model.parameters(), lr=0.1, momentum=0.0)",
    )
    assert agent.validate(value, {1: "MNIST 90"}, [1, 2, 3]).settings.graph
    value["source"] = value["source"].replace("momentum=0.0", "momentum=0.9")
    assert not agent.validate(value, {1: "MNIST 90"}, [1, 2, 3]).settings.graph


def test_missing_reference_never_claims_parity():
    from paper_repro.analyzer import compute_metric_stats, audit_ablations, evaluate_paper_value
    from paper_repro.schemas import MetricRecord

    rows = [
        compute_metric_stats(
            MetricRecord(
                dataset="MNIST",
                metric_name="accuracy",
                variant_name=k,
                experiment_type=k,
                seeds=[1, 2, 3],
                repro_values=vals,
            )
        )
        for k, vals in [("main", [97, 98, 97]), ("ablation", [90, 89, 90])]
    ]
    assessment = evaluate_paper_value("experiment", rows, audit_ablations(rows))
    assert assessment.comparison_verdict.value == "inconclusive"
    assert not assessment.recommended_for_kb and "None" not in assessment.one_line_summary


def test_generated_custom_source_campaign(tmp_path, monkeypatch):
    from paper_repro.schemas import ResourceProfile

    monkeypatch.setattr(
        "paper_repro.orchestrator.probe_local_resources", lambda: ResourceProfile(hostname="local")
    )
    value = result()
    value["settings"]["profile"] = "custom"
    value["plan"]["dataset"] = "synthetic"
    value["plan"]["arms"][0]["paper_value"] = None
    value["source"] = """
import numpy as np
def run_experiment(variant,seed,data_dir,device):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((200,2))
    y = (x[:,0] > 0)
    col = 0 if variant == 'full' else 1
    return 100 * np.mean((x[:,col] > 0) == y)
"""
    monkeypatch.setattr(agent, "request_json", lambda *a: (value, dict(model="test", tokens=1)))
    c = TestClient(create_app(tmp_path))
    path = c.post("/api/uploads/pdf", content=pdf()).json()["pdf_path"]
    task = c.post(
        "/api/tasks", json=dict(title="Custom", pdf_path=path, requirement=dict(min_gpus=0, estimated_vram_gb=0))
    ).json()
    base = "/api/tasks/" + task["task_id"]
    c.post(base + "/probe").raise_for_status()
    draft = c.post(base + "/generate", json={}).json()
    params = dict(script_path=draft["script_path"])
    params["approval"] = c.post(base + "/preview", json=params).json()["approval"]
    out = c.post(base + "/campaign", json=params).json()
    assert out["stage"] == "completed" and len(out["metrics"]) == 2, out["error"]
    assert out["metrics"][0]["repro_mean"] == 100
    assert out["metrics"][1]["repro_mean"] < 70
    assert not out["in_kb"] and not out["assessment"]["recommended_for_kb"]
    assert out["campaign"]["generation"]["pdf_sha256"] == draft["pdf_sha256"]

def test_research_pause_resume_and_archive(tmp_path, monkeypatch):
    import threading
    import time
    from paper_repro.schemas import ResourceProfile
    from paper_repro import codex_cli

    ready = threading.Event()
    release = threading.Event()
    calls = []
    def respond(prompt, data, **kwargs):
        calls.append(prompt)
        if "experiments 数组" in prompt:
            ready.set()
            assert release.wait(10)
            reply = dict(problem="分析分类性能", experiments=[
                dict(title="分类", reference="第 1 页 90", pages=[1])])
        elif "action" in prompt:
            if data["experiment"]["trials"]:
                reply = dict(action="finish", best=0, matched=False, conclusion="低于论文")
            else:
                reply = dict(action="run", parameters="原始设定")
        elif "implement an experiment" in prompt:
            reply = result()
            reply["settings"]["profile"] = "custom"
            reply["source"] = "def run_experiment(variant, seed, data_dir, device):\n    return 82 if variant == 'full' else 81"
        else:
            reply = dict(conclusion="存在小幅改善", evidence="三组测量", critique="证据有限", value="conditional")
        return reply, dict(model="test")
    monkeypatch.setattr(codex_cli, "request_json", respond)
    monkeypatch.setattr("paper_repro.research.find_source",lambda *args: ("",[]))
    monkeypatch.setattr("paper_repro.orchestrator.probe_local_resources",lambda: ResourceProfile(hostname="local"))
    c = TestClient(create_app(tmp_path))
    path = c.post("/api/uploads/pdf", content=pdf()).json()["pdf_path"]
    key = c.post("/api/tasks", json=dict(title="queue",pdf_path=path,requirement=dict(min_gpus=0,estimated_vram_gb=0))).json()["task_id"]
    base = "/api/tasks/" + key
    def wait_for(state):
        for _ in range(250):
            job = c.get("/api/research").json()[0]["report"]
            assert not job.get("error"), job.get("error")
            if job["state"] == state:
                return job
            time.sleep(.1)
        pytest.fail(str(job))
    c.post(base+"/research",json={}).raise_for_status()
    assert ready.wait(5)
    c.post(base+"/pause").raise_for_status()
    release.set()
    wait_for("已暂停")
    c.post(base+"/research", json=dict(feedback="继续核对")).raise_for_status()
    job = wait_for("已完成")
    assert job["items"][0]["status"] == "未达标"
    assert job["items"][0]["count"] == 1
    assert c.get(base).json()["in_kb"]
    assert sum("experiments 数组" in p for p in calls) == 1
