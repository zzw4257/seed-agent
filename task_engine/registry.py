from __future__ import annotations

import difflib
import os
import re
from pathlib import Path
from typing import Any

import yaml

from .models import TaskDefinition


_STOPWORDS = {
    "a",
    "an",
    "and",
    "the",
    "to",
    "of",
    "on",
    "in",
    "for",
    "with",
    "from",
    "into",
    "at",
    "by",
    "all",
    "any",
    "task",
    "attached",
    "attach",
    "network",
    "live",
}

_SYNONYM_GROUPS = [
    {"mail", "email", "smtp"},
    {"debug", "diagnose", "diagnosis", "troubleshoot", "troubleshooting", "investigate", "rootcause"},
    {"reachability", "reachable", "connectivity"},
    {"bgp", "routing", "route"},
    {"security", "abuse", "defense", "offense"},
    {"hijack", "hijacking"},
]

_SYNONYM_MAP = {
    token: group - {token}
    for group in _SYNONYM_GROUPS
    for token in group
}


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

    @staticmethod
    def _normalize_text(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().lower()).strip()

    @classmethod
    def _tokenize(cls, value: str) -> set[str]:
        tokens: set[str] = set()
        for raw in cls._normalize_text(value).split():
            if not raw or raw in _STOPWORDS:
                continue
            tokens.add(raw)
            tokens.update(_SYNONYM_MAP.get(raw, set()))
        return tokens

    def resolve(self, task_id: str, *, hint_text: str = "") -> TaskDefinition:
        task = self._tasks.get(task_id)
        if task is not None:
            return task

        query = self._normalize_text(task_id)
        hint = self._normalize_text(hint_text)
        combined_query = f"{query} {hint}".strip()
        if not combined_query:
            raise KeyError(f"Unknown task_id: {task_id}")

        query_tokens = self._tokenize(combined_query)
        task_id_tokens = self._tokenize(query)

        scored: list[tuple[float, TaskDefinition]] = []
        for current in self._tasks.values():
            weighted_fields = [
                (self._normalize_text(current.task_id), 3.0),
                (self._normalize_text(current.title), 2.5),
                (self._normalize_text(current.track), 2.0),
                (self._normalize_text(current.baseline), 2.0),
                (self._normalize_text(current.scenario_class), 1.5),
                (self._normalize_text(current.objective_template), 2.0),
                (self._normalize_text(" ".join(current.skill_patterns)), 1.0),
                (self._normalize_text(" ".join(current.evidence_requirements)), 1.0),
                (self._normalize_text(" ".join(current.acceptance_checks)), 0.5),
            ]
            score = 0.0
            for haystack, weight in weighted_fields:
                if not haystack:
                    continue
                haystack_tokens = self._tokenize(haystack)
                ratio = difflib.SequenceMatcher(None, combined_query, haystack).ratio()
                overlap = 0.0
                if query_tokens:
                    overlap = len(query_tokens & haystack_tokens) / len(query_tokens)
                score += (overlap * weight) + (ratio * weight * 0.35)

                raw_haystack_tokens = set(haystack.split())
                if task_id_tokens and task_id_tokens <= haystack_tokens:
                    score += weight * 0.6
                elif task_id_tokens and task_id_tokens & raw_haystack_tokens:
                    score += weight * 0.15 * len(task_id_tokens & raw_haystack_tokens)

            scored.append((score, current))

        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored or scored[0][0] < 1.2:
            raise KeyError(f"Unknown task_id: {task_id}")
        return scored[0][1]

    def _normalize_track(self, track: str) -> str:
        track_norm = (track or "all").strip().lower()
        if track_norm == "all":
            return "all"
        known = {task.track.lower() for task in self._tasks.values()}
        return track_norm if track_norm in known else "all"

    def _normalize_baseline(self, baseline: str) -> str:
        baseline_norm = (baseline or "all").strip().lower()
        if baseline_norm == "all":
            return "all"
        known = {task.baseline.lower() for task in self._tasks.values()}
        return baseline_norm if baseline_norm in known else "all"

    def list(self, track: str = "all", baseline: str = "all") -> list[TaskDefinition]:
        track_norm = self._normalize_track(track)
        baseline_norm = self._normalize_baseline(baseline)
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
                    "scenario_class": task.scenario_class,
                    "stages": list(task.stages),
                    "policy_by_stage": dict(task.policy_by_stage),
                    "scale_hints": list(task.scale_hints),
                    "rollback_required": bool(task.rollback_required),
                    "evidence_requirements": list(task.evidence_requirements),
                    "skill_patterns": list(task.skill_patterns),
                    "required_inputs": [spec.id for spec in task.required_inputs if spec.required],
                    "source": self._task_sources.get(task.task_id, ""),
                }
            )
        return out
