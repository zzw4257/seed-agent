from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from .models import TaskDefinition


def _default_task_dirs() -> list[Path]:
    env_paths = (os.environ.get("SEED_AGENT_TASKS_DIR") or "").strip()
    if env_paths:
        return [Path(raw).expanduser().resolve() for raw in env_paths.split(os.pathsep) if raw.strip()]

    repo_root = Path(__file__).resolve().parents[1]
    candidates = [
        repo_root / "examples" / "agent-missions" / "tasks",
        repo_root.parent / "examples" / "agent-missions" / "tasks",
        repo_root.parent.parent / "examples" / "agent-missions" / "tasks",
        repo_root.parent / "seed-email-service" / "examples" / "agent-missions" / "tasks",
    ]
    deduped: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key not in seen:
            deduped.append(path)
            seen.add(key)
    return deduped


class TaskRegistry:
    def __init__(self, task_dirs: list[str | os.PathLike[str]] | None = None):
        if task_dirs is None:
            self.task_dirs = _default_task_dirs()
        else:
            self.task_dirs = [Path(raw).expanduser().resolve() for raw in task_dirs]
        self._tasks: dict[str, TaskDefinition] = {}
        self._task_sources: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        tasks: dict[str, TaskDefinition] = {}
        sources: dict[str, str] = {}
        for task_dir in self.task_dirs:
            if not task_dir.exists() or not task_dir.is_dir():
                continue
            for path in sorted(task_dir.glob("*.yaml")):
                parsed = self._load_yaml(path)
                task = TaskDefinition.model_validate(parsed)
                if task.task_id in tasks:
                    raise ValueError(
                        f"Duplicate task_id '{task.task_id}' in {path} and {sources[task.task_id]}"
                    )
                tasks[task.task_id] = task
                sources[task.task_id] = str(path)
        self._tasks = tasks
        self._task_sources = sources

    @staticmethod
    def _load_yaml(path: Path) -> dict[str, Any]:
        content = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(content, dict):
            raise ValueError(f"Task file must contain a YAML object: {path}")
        return content

    def get(self, task_id: str) -> TaskDefinition:
        task = self._tasks.get(task_id)
        if task is None:
            raise KeyError(f"Unknown task_id: {task_id}")
        return task

    def list(self, track: str = "all", baseline: str = "all") -> list[TaskDefinition]:
        track_norm = (track or "all").strip().lower()
        baseline_norm = (baseline or "all").strip().lower()
        rows = []
        for task in self._tasks.values():
            if track_norm != "all" and task.track.lower() != track_norm:
                continue
            if baseline_norm != "all" and task.baseline.lower() != baseline_norm:
                continue
            rows.append(task)
        rows.sort(key=lambda item: item.task_id)
        return rows

    def list_summary(self, track: str = "all", baseline: str = "all") -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for task in self.list(track=track, baseline=baseline):
            out.append(
                {
                    "task_id": task.task_id,
                    "title": task.title,
                    "track": task.track,
                    "baseline": task.baseline,
                    "stages": list(task.stages),
                    "policy_by_stage": dict(task.policy_by_stage),
                    "required_inputs": [spec.id for spec in task.required_inputs if spec.required],
                    "source": self._task_sources.get(task.task_id, ""),
                }
            )
        return out

