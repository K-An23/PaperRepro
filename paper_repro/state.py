"""Atomic state persistence inspired by DRZIAN state_helpers.py."""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from pathlib import Path

from .schemas import PaperTask, TaskStage, utc_now_iso


DEFAULT_WORKSPACE = Path(os.environ.get("PAPER_REPRO_HOME", "D:/ZIAN_Cache/PaperRepro"))


def ensure_workspace(workspace: Path | None = None) -> Path:
    root = Path(workspace) if workspace else DEFAULT_WORKSPACE
    (root / "tasks").mkdir(parents=True, exist_ok=True)
    (root / "kb" / "entries").mkdir(parents=True, exist_ok=True)
    (root / "kb" / "by_category").mkdir(parents=True, exist_ok=True)
    (root / "uploads").mkdir(parents=True, exist_ok=True)
    return root


def _publish(temp, path):
    # Windows readers can briefly hold a handle without FILE_SHARE_DELETE.
    # Never truncate the destination or retry unrelated filesystem errors.
    for delay in (0.01, 0.02, 0.04, 0.08, 0.16, 0.32):
        try:
            os.replace(temp, path)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)
    os.replace(temp, path)


def atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        _publish(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        _publish(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _read_text(path: Path) -> str:
    for delay in (0.005, 0.01, 0.02, 0.04, 0.08):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)
    return path.read_text(encoding="utf-8")


class TaskStore:
    """Thread/process-safe atomic store for PaperTask records."""

    def __init__(self, workspace: Path | None = None) -> None:
        self.workspace = ensure_workspace(workspace)
        self.tasks_dir = self.workspace / "tasks"

    def new_task_id(self, title: str) -> str:
        slug = "".join(c.lower() if c.isalnum() else "-" for c in title).strip("-")
        slug = "-".join(part for part in slug.split("-") if part)[:32] or "paper"
        return f"{slug}-{uuid.uuid4().hex[:6]}"

    def task_dir(self, task_id: str) -> Path:
        if not task_id or task_id in {".",".."} or not all(c.isalnum() or c == "-" for c in task_id):
            raise ValueError("无效任务 ID")
        return self.tasks_dir / task_id

    def state_path(self, task_id: str) -> Path:
        return self.task_dir(task_id) / "STATE.json"

    def save(self, task: PaperTask) -> PaperTask:
        task.updated_at = utc_now_iso()
        tdir = self.task_dir(task.task_id)
        tdir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.state_path(task.task_id), task.model_dump(mode="json"))
        return task

    def load(self, task_id: str) -> PaperTask:
        path = self.state_path(task_id)
        if not path.exists():
            raise FileNotFoundError(f"Task not found: {task_id}")
        data = json.loads(_read_text(path))
        return PaperTask.model_validate(data)

    def list_tasks(self) -> list[PaperTask]:
        tasks: list[PaperTask] = []
        if not self.tasks_dir.exists():
            return tasks
        for entry in sorted(self.tasks_dir.iterdir()):
            state_file = entry / "STATE.json"
            if state_file.is_file():
                try:
                    tasks.append(PaperTask.model_validate(json.loads(_read_text(state_file))))
                except Exception:
                    continue
        tasks.sort(key=lambda t: t.updated_at, reverse=True)
        return tasks

    def append_log(self, task_id: str, message: str, stage: TaskStage | None = None) -> PaperTask:
        task = self.load(task_id)
        ts = datetime_short()
        task.logs.append(f"[{ts}] {message}")
        if stage is not None:
            task.stage = stage
        return self.save(task)

    def delete(self, task_id: str) -> bool:
        tdir = self.task_dir(task_id)
        if not tdir.exists():
            return False
        import shutil
        shutil.rmtree(tdir)
        return True


def datetime_short() -> str:
    return utc_now_iso()[11:19] + "Z"
