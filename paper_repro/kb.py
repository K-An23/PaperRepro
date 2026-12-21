"""User-approved Reproduction Knowledge Base (KB) with multi-label actionable indexing.

Design rules:
- Papers enter the KB ONLY via explicit user action (single or batch approve).
- Background smart classification assigns concrete multi-label categories (NO "other")
  and maps directly to RSI fine-tuning modules so downstream agents can query by category.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from .classifier import TAXONOMY_BY_SLUG, classify_paper, list_taxonomy
from .schemas import KBEntry, PaperTask, ValueDecision, utc_now_iso
from .state import atomic_write_json, ensure_workspace


class ReproductionKB:
    def __init__(self, workspace: Path | None = None) -> None:
        self.workspace = ensure_workspace(workspace)
        self.kb_dir = self.workspace / "kb"
        self.entries_dir = self.kb_dir / "entries"
        self.by_cat_dir = self.kb_dir / "by_category"
        self.index_path = self.kb_dir / "index.json"
        self.rsi_export_path = self.kb_dir / "rsi_export.json"

    def _load_all_entries(self) -> list[KBEntry]:
        entries: list[KBEntry] = []
        if not self.entries_dir.exists():
            return entries
        for f in sorted(self.entries_dir.glob("*.json")):
            try:
                entries.append(KBEntry.model_validate(json.loads(f.read_text(encoding="utf-8"))))
            except Exception:
                continue
        entries.sort(key=lambda e: e.added_at, reverse=True)
        return entries

    def _rebuild_indexes(self) -> dict:
        entries = self._load_all_entries()
        by_category: dict[str, list[dict]] = {}
        by_rsi_module: dict[str, list[dict]] = {}

        for e in entries:
            summary = {
                "entry_id": e.entry_id,
                "task_id": e.task_id,
                "title": e.title,
                "arxiv_id": e.arxiv_id,
                "categories": e.categories,
                "rsi_modules": e.rsi_modules,
                "task_overview": e.task_overview,
                "core_insight": e.core_insight,
                "one_line_repro_summary": e.one_line_repro_summary,
                "value_decision": e.value_decision.value,
                "repro_code_dir": e.repro_code_dir,
            }
            for cat in e.categories:
                by_category.setdefault(cat, []).append(summary)
            for mod in e.rsi_modules:
                by_rsi_module.setdefault(mod, []).append(summary)

        # Write per-category files for fast agent lookup
        for old in self.by_cat_dir.glob("*.json"):
            old.unlink()
        for cat, items in by_category.items():
            safe_name = cat.replace("/", "__") + ".json"
            spec = TAXONOMY_BY_SLUG.get(cat)
            atomic_write_json(
                self.by_cat_dir / safe_name,
                {
                    "category": cat,
                    "name_zh": spec.name_zh if spec else cat,
                    "rsi_module": spec.rsi_module if spec else "",
                    "count": len(items),
                    "entries": items,
                },
            )

        index_payload = {
            "generated_at": utc_now_iso(),
            "total_entries": len(entries),
            "taxonomy": list_taxonomy(),
            "category_counts": {k: len(v) for k, v in by_category.items()},
            "rsi_module_counts": {k: len(v) for k, v in by_rsi_module.items()},
            "entries": [e.model_dump(mode="json") for e in entries],
        }
        atomic_write_json(self.index_path, index_payload)

        # Standard export file directly consumable by RSI-Tune Knowledge Base
        eligible = [e for e in entries if e.verified and e.value_decision != ValueDecision.NOT_VALUABLE]
        allowed = {e.entry_id for e in eligible}
        rsi_export = {
            "schema_version": 2,
            "source": "PaperRepro",
            "generated_at": utc_now_iso(),
            "by_rsi_module": {k: [v for v in rows if v["entry_id"] in allowed]
                              for k,rows in by_rsi_module.items()},
            "entries": [e.model_dump(mode="json") for e in eligible],
        }
        atomic_write_json(self.rsi_export_path, rsi_export)
        return index_payload

    def ingest_task(
        self,
        task: PaperTask,
        override_categories: list[str] | None = None,
    ) -> KBEntry:
        """Explicitly ingest a user-approved paper reproduction task into KB."""
        metrics_text = " ".join(f"{m.variant_name} {m.metric_name}" for m in task.metrics)
        auto_cats, auto_mods = classify_paper(
            title=task.title,
            overview=task.task_overview,
            insight=task.claimed_insight,
            metrics_text=metrics_text,
        )
        categories = [c for c in (override_categories or task.suggested_categories or auto_cats) if c in TAXONOMY_BY_SLUG]
        if not categories:
            categories = auto_cats
        rsi_modules = sorted({TAXONOMY_BY_SLUG[c].rsi_module for c in categories if c in TAXONOMY_BY_SLUG}) or auto_mods

        entry_id = task.kb_entry_id or f"kb-{uuid.uuid4().hex[:8]}"
        repro_dir = Path(task.artifact.source_dir) if task.artifact.source_dir else Path("")
        entry = KBEntry(
            verified=bool(task.assessment_version == 2 and task.evaluated_from_run
                          and not task.is_demo and not task.title.startswith("[示例]")
                          and task.assessment and task.assessment.recommended_for_kb),
            entry_id=entry_id,
            task_id=task.task_id,
            title=task.title,
            arxiv_id=task.arxiv_id,
            repo_url=task.repo_url,
            categories=categories,
            rsi_modules=rsi_modules,
            task_overview=task.task_overview or f"复现论文《{task.title}》并验证核心方法与消融结论。",
            core_insight=task.claimed_insight or (task.assessment.critical_review if task.assessment else ""),
            one_line_repro_summary=task.assessment.one_line_summary if task.assessment else "",
            comparison_verdict=task.assessment.comparison_verdict if task.assessment else "inconclusive",
            value_decision=task.assessment.value_decision if task.assessment else ValueDecision.CONDITIONAL,
            statistical_evidence=task.assessment.statistical_support if task.assessment else "",
            applicability_conditions=(
                [task.adaptation.conclusion_impact_analysis]
                if task.adaptation and task.adaptation.needed
                else ["未降配或手工录入，具体条件见实验记录"]
            ),
            limitations=task.assessment.caveats if task.assessment else [],
            repro_code_dir=str(repro_dir),
            dockerfile_path=str(repro_dir / "Dockerfile") if task.artifact.source_dir else "",
            repro_steps_path=str(repro_dir / "REPRO_STEPS.md") if task.artifact.source_dir else "",
            key_metrics=[
                {
                    "type": m.experiment_type,
                    "variant": m.variant_name,
                    "metric": m.metric_name,
                    "paper": m.paper_value,
                    "repro_mean": m.repro_mean,
                    "repro_std": m.repro_std,
                    "delta_pct": m.delta_pct,
                    "status": m.status.value,
                }
                for m in task.metrics
            ],
        )

        atomic_write_json(self.entries_dir / f"{entry_id}.json", entry.model_dump(mode="json"))
        self._rebuild_indexes()
        return entry

    def suspend(self, entry_id: str):
        for entry in self._load_all_entries():
            if entry.entry_id == entry_id:
                entry.verified = False
                atomic_write_json(self.entries_dir / f"{entry_id}.json", entry.model_dump(mode="json"))
                self._rebuild_indexes()
                break

    def remove_entry(self, entry_id: str) -> bool:
        import re
        if not re.fullmatch("kb-[0-9a-f]{8}", entry_id):
            raise ValueError("无效条目 ID")
        path = self.entries_dir / f"{entry_id}.json"
        if not path.exists():
            return False
        path.unlink()
        self._rebuild_indexes()
        return True

    def list_entries(self, category: str | None = None, rsi_module: str | None = None) -> list[KBEntry]:
        entries = self._load_all_entries()
        if category:
            entries = [e for e in entries if category in e.categories]
        if rsi_module:
            entries = [e for e in entries if rsi_module in e.rsi_modules]
        return entries

    def get_index(self) -> dict:
        if not self.index_path.exists():
            return self._rebuild_indexes()
        return json.loads(self.index_path.read_text(encoding="utf-8"))
