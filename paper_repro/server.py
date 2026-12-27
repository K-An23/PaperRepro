"""FastAPI backend server for PaperRepro."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .desktop import create_app as create_app
from .campaign import CampaignRequest
from .assets import AssetRequest
from .research import Research, Start
from .pdf_agent import GenerateRequest
from .classifier import list_taxonomy
from .orchestrator import PaperReproOrchestrator
from .resource import probe_local_resources, probe_ssh_resources
from .schemas import (
    BugFixRecord,
    MetricRecord,
    PaperResourceRequirement,
    SourceBasis,
    SSHConfig,
    TaskStage,
)
from .ssh_runner import SSHRunner

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class CreateTaskRequest(BaseModel):
    title: str
    arxiv_id: str = ""
    pdf_path: str = ""
    repo_url: str = ""
    source_basis: SourceBasis | None = None
    task_overview: str = ""
    claimed_insight: str = ""
    execution_target: str = "local"
    ssh_config: SSHConfig | None = None
    requirement: PaperResourceRequirement = Field(default_factory=PaperResourceRequirement)


class AdaptationDecisionRequest(BaseModel):
    approved: bool
    user_note: str = ""
    custom_adapted_setting: dict[str, Any] | None = None


class ExecuteCommandRequest(BaseModel):
    command: str
    stage: TaskStage = TaskStage.RUNNING_MAIN
    timeout_sec: int = Field(default=1800, ge=1)
    script_path: str = ""


class EvaluateMetricsRequest(BaseModel):
    metrics: list[MetricRecord] | None = None
    bug_fixes: list[BugFixRecord] = Field(default_factory=list)
    code_vs_paper_diffs: list[str] = Field(default_factory=list)


class KBIngestRequest(BaseModel):
    categories: list[str] | None = None


class KBBatchIngestRequest(BaseModel):
    task_ids: list[str]


def create_legacy_app(workspace: Path | None = None) -> FastAPI:
    app = FastAPI(title="PaperRepro API", version="0.6.0")

    @app.middleware("http")
    async def same_origin(request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
            return JSONResponse({"detail":"不接受跨站请求"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ValueError)
    async def bad_input(request, exc):
        return JSONResponse({"detail":str(exc)}, status_code=400)

    @app.exception_handler(FileNotFoundError)
    async def missing(request, exc):
        return JSONResponse({"detail":str(exc)}, status_code=404)

    @app.exception_handler(RuntimeError)
    async def runtime_error(request, exc):
        return JSONResponse({"detail":str(exc)}, status_code=422)

    orch = PaperReproOrchestrator(workspace=workspace)
    research = Research(orch)

    @app.get("/api/research")
    def reports():
        return [dict(task_id=t.task_id,title=t.title,stage=t.stage.value,in_kb=t.in_kb,
                     repo=t.repo_url,source=t.artifact.source_basis, bundle=t.artifact.source_dir,
                     value=t.assessment.value_decision.value if t.assessment else "",
                     report=research.view(t)) for t in orch.store.list_tasks()
                if not t.is_demo and not t.title.startswith("[示例]")]

    @app.post("/api/tasks/{task_id}/research")
    def launch(task_id: str, req: Start):
        return research.start(task_id, req)

    @app.post("/api/tasks/{task_id}/pause")
    def pause(task_id: str):
        return research.pause(task_id)
    app.state.orchestrator = orch

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "workspace": str(orch.store.workspace)}

    @app.get("/api/taxonomy")
    def get_taxonomy() -> list[dict]:
        return list_taxonomy()

    @app.post("/api/ssh/test")
    def test_ssh(cfg: SSHConfig) -> dict:
        runner = SSHRunner(cfg)
        ok, output = runner.test_connection()
        if not ok:
            return {"ok": False, "message": output, "profile": None}
        try:
            profile = probe_ssh_resources(cfg).model_dump(mode="json")
        except Exception as exc:
            return {"ok": True, "message": output, "profile": None, "warning": str(exc)}
        return {"ok": True, "message": output, "profile": profile}

    @app.get("/api/resources/local")
    def local_resources() -> dict:
        return probe_local_resources().model_dump(mode="json")

    @app.get("/api/tasks")
    def list_tasks() -> list[dict]:
        return [t.model_dump(mode="json") for t in orch.store.list_tasks()]

    @app.post("/api/uploads/pdf")
    async def upload_pdf(request: Request):
        import hashlib
        from io import BytesIO
        from pypdf import PdfReader

        data = bytearray()
        async for part in request.stream():
            if len(data)+len(part)>32*1024*1024:
                raise HTTPException(413, "文件超过 32 MB，请直接填写本机路径")
            data.extend(part)
        if not data.startswith(b"%PDF-"):
            raise HTTPException(400, "仅支持 PDF")
        try:
            pages = len(PdfReader(BytesIO(data)).pages)
        except Exception:
            raise HTTPException(400, "PDF 损坏或需要密码")
        path = orch.store.workspace / "uploads" / (hashlib.sha256(data).hexdigest()+".pdf")
        if not path.exists():
            path.write_bytes(data)
        return {"pdf_path":str(path.resolve()),"pages":pages}

    @app.post("/api/tasks")
    def create_task(req: CreateTaskRequest) -> dict:
        task = orch.create_task(
            title=req.title,
            arxiv_id=req.arxiv_id,
            pdf_path=req.pdf_path,
            repo_url=req.repo_url,
            source_basis=req.source_basis,
            task_overview=req.task_overview,
            claimed_insight=req.claimed_insight,
            execution_target=req.execution_target,
            ssh_config=req.ssh_config,
            requirement=req.requirement,
        )
        return task.model_dump(mode="json")

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str) -> dict:
        try:
            return orch.store.load(task_id).model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.delete("/api/tasks/{task_id}")
    def delete_task(task_id: str) -> dict:
        if not orch.delete_task(task_id):
            raise HTTPException(status_code=404, detail="Task not found")
        return {"deleted": task_id}

    @app.post("/api/tasks/{task_id}/probe")
    def probe_task_resources(task_id: str) -> dict:
        try:
            return orch.probe_and_check_resources(task_id).model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/tasks/{task_id}/adaptation")
    def decide_adaptation(task_id: str, req: AdaptationDecisionRequest) -> dict:
        try:
            return orch.decide_adaptation(
                task_id,
                approved=req.approved,
                user_note=req.user_note,
                custom_adapted_setting=req.custom_adapted_setting,
            ).model_dump(mode="json")
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/tasks/{task_id}/generate")
    def generate(task_id: str, req: GenerateRequest):
        return orch.generate_experiment(task_id, req)

    @app.get("/api/tasks/{task_id}/source")
    def source(task_id: str):
        draft = orch.store.load(task_id).draft
        if not draft:
            raise ValueError("尚未生成实验")
        return {"source": Path(draft["script_path"]).read_text(encoding="utf8")}

    @app.post("/api/tasks/{task_id}/preview")
    def preview(task_id: str, req: CampaignRequest):
        return req.prepare(orch.store.load(task_id))[1]

    @app.post("/api/tasks/{task_id}/campaign/{run_id}/stop")
    def stop(task_id: str, run_id: str):
        orch.stop_campaign(task_id, run_id)
        return {"stopping": True}

    @app.post("/api/tasks/{task_id}/campaign")
    def campaign(task_id: str, req: CampaignRequest):
        try:
            return orch.run_campaign(task_id, req)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @app.post("/api/tasks/{task_id}/execute")
    def execute_command(task_id: str, req: ExecuteCommandRequest) -> dict:
        try:
            return orch.execute_command(
                task_id=task_id,
                command=req.command,
                stage=req.stage,
                timeout_sec=req.timeout_sec,
                script_path=req.script_path,
            ).model_dump(mode="json")
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/tasks/{task_id}/codex-review")
    def review_with_codex(task_id: str):
        return orch.review_with_codex(task_id)

    @app.post("/api/tasks/{task_id}/assets/resolve")
    def resolve_assets(task_id: str, req: AssetRequest):
        return orch.resolve_assets(task_id, req)

    @app.post("/api/tasks/{task_id}/assets/prepare")
    def prepare_assets(task_id: str):
        return orch.prepare_assets(task_id)

    @app.post("/api/tasks/{task_id}/evaluate")
    def evaluate_task(task_id: str, req: EvaluateMetricsRequest) -> dict:
        try:
            return orch.record_metrics_and_evaluate(
                task_id=task_id,
                metrics=req.metrics,
                bug_fixes=req.bug_fixes,
                code_vs_paper_diffs=req.code_vs_paper_diffs,
            ).model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/tasks/{task_id}/kb")
    def ingest_single(task_id: str, req: KBIngestRequest) -> dict:
        try:
            task, entry = orch.ingest_to_kb(task_id, categories=req.categories)
            return {"task": task.model_dump(mode="json"), "entry": entry}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/kb/batch")
    def ingest_batch(req: KBBatchIngestRequest) -> dict:
        entries = orch.batch_ingest_to_kb(req.task_ids)
        return {"count": len(entries), "entries": entries}

    @app.get("/api/kb")
    def get_kb(category: str | None = None, rsi_module: str | None = None) -> dict:
        idx = orch.kb.get_index()
        entries = [e.model_dump(mode="json") for e in orch.kb.list_entries(category=category, rsi_module=rsi_module)]
        return {
            "total_entries": idx.get("total_entries", len(entries)),
            "category_counts": idx.get("category_counts", {}),
            "rsi_module_counts": idx.get("rsi_module_counts", {}),
            "rsi_export_path": str(orch.kb.rsi_export_path),
            "entries": entries,
        }

    @app.delete("/api/kb/{entry_id}")
    def delete_kb_entry(entry_id: str) -> dict:
        if not orch.kb.remove_entry(entry_id):
            raise HTTPException(status_code=404, detail="KB entry not found")
        for task in orch.store.list_tasks():
            if task.kb_entry_id == entry_id:
                task.in_kb = False
                task.kb_entry_id = None
                orch.store.save(task)
        return {"deleted": entry_id}

    @app.post("/api/demo/load")
    def load_demo_cases() -> dict:
        """Explicitly load 3 representative demonstration cases (marked clearly as demo)."""
        created: list[dict] = []

        # Case 1: Surpassed & Valuable (DoRA)
        t1 = orch.create_task(
            title="[示例] DoRA: Weight-Decomposed Low-Rank Adaptation",
            arxiv_id="2402.09353",
            repo_url="https://github.com/NVlabs/DoRA",
            task_overview="将预训练权重分解为幅度与方向分量，仅对方向分量做低秩更新以逼近全量微调学习模式。",
            claimed_insight="解耦幅度与方向更新可显著提升低秩适配器的表达能力且无额外推理开销。",
            requirement=PaperResourceRequirement(estimated_vram_gb=22.0, min_gpus=1, estimated_hours_full=1.5, base_model="Qwen2.5-3B", dataset_name="Commonsense170K"),
        )
        t1 = orch.probe_and_check_resources(t1.task_id)
        if t1.adaptation and t1.adaptation.needed:
            t1 = orch.decide_adaptation(t1.task_id, approved=True, user_note="示例自动确认")
        t1 = orch.record_metrics_and_evaluate(
            t1.task_id,
            metrics=[
                MetricRecord(experiment_type="main", variant_name="DoRA (Full Method)", metric_name="Accuracy", higher_is_better=True, paper_value=81.4, repro_values=[82.1, 81.9, 82.4]),
                MetricRecord(experiment_type="ablation", variant_name="w/o Magnitude Decomposition (LoRA)", metric_name="Accuracy", higher_is_better=True, paper_value=78.9, repro_values=[79.0, 78.7, 79.2]),
                MetricRecord(experiment_type="ablation", variant_name="w/o Direction Norm", metric_name="Accuracy", higher_is_better=True, paper_value=79.5, repro_values=[79.3, 79.6, 79.1]),
            ],
            bug_fixes=[BugFixRecord(file_path="peft_dora.py", issue="bf16 下范数计算精度溢出", fix_summary="范数分母转 fp32 计算后回转 bf16，未改变数学逻辑")],
        )
        created.append(t1.model_dump(mode="json"))

        # Case 2: Main strong BUT ablation suspicious -> Strict rejection!
        t2 = orch.create_task(
            title="[示例] Adaptive Token-Weighted SFT (消融异常案例)",
            arxiv_id="2501.00001",
            task_overview="宣称通过动态 Token 熵加权损失大幅提升指令微调准确率。",
            claimed_insight="按 token 熵动态重加权交叉熵可聚焦难 token 并提升泛化。",
            requirement=PaperResourceRequirement(estimated_vram_gb=16.0, min_gpus=1, estimated_hours_full=1.0, base_model="Qwen2.5-1.5B", dataset_name="Alpaca-Cleaned"),
        )
        t2 = orch.probe_and_check_resources(t2.task_id)
        if t2.adaptation and t2.adaptation.needed:
            t2 = orch.decide_adaptation(t2.task_id, approved=True, user_note="示例自动确认")
        t2 = orch.record_metrics_and_evaluate(
            t2.task_id,
            metrics=[
                MetricRecord(experiment_type="main", variant_name="Entropy-Weighted SFT", metric_name="Macro-F1", higher_is_better=True, paper_value=74.2, repro_values=[74.0, 74.3, 74.1]),
                MetricRecord(experiment_type="ablation", variant_name="w/o Entropy Weighting (Standard SFT)", metric_name="Macro-F1", higher_is_better=True, paper_value=70.5, repro_values=[73.9, 74.1, 73.8]),
            ],
        )
        created.append(t2.model_dump(mode="json"))

        # Case 3: Slightly below paper claim yet statistically significant vs ablation -> Conditional
        t3 = orch.create_task(
            title="[示例] SimPO: Simple Preference Optimization without Reference Model",
            arxiv_id="2405.14734",
            repo_url="https://github.com/princeton-nlp/SimPO",
            task_overview="使用序列平均对数概率作为隐式奖励并引入目标边际，去除 DPO 对参考模型的显存依赖。",
            claimed_insight="长度归一化隐式奖励 + 目标 margin 能在省去参考模型的同时稳定对齐效果。",
            requirement=PaperResourceRequirement(estimated_vram_gb=40.0, min_gpus=1, estimated_hours_full=3.0, base_model="Mistral-7B", dataset_name="UltraFeedback"),
        )
        t3 = orch.probe_and_check_resources(t3.task_id)
        if t3.adaptation and t3.adaptation.needed:
            t3 = orch.decide_adaptation(t3.task_id, approved=True, user_note="24G 适配方案验证")
        t3 = orch.record_metrics_and_evaluate(
            t3.task_id,
            metrics=[
                MetricRecord(experiment_type="main", variant_name="SimPO", metric_name="WinRate", higher_is_better=True, paper_value=44.7, repro_values=[42.8, 43.1, 42.6]),
                MetricRecord(experiment_type="ablation", variant_name="w/o Length Normalization", metric_name="WinRate", higher_is_better=True, paper_value=38.2, repro_values=[37.4, 37.9, 37.1]),
                MetricRecord(experiment_type="ablation", variant_name="w/o Target Margin", metric_name="WinRate", higher_is_better=True, paper_value=40.1, repro_values=[39.2, 39.5, 39.0]),
            ],
        )
        created.append(t3.model_dump(mode="json"))

        return {"loaded": len(created), "tasks": created}

    if WEB_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(WEB_DIR / "index.html")

    return app
