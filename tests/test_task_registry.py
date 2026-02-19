from pathlib import Path

import pytest

from task_engine.registry import TaskRegistry


def _write_task(path: Path, *, task_id: str = "TS_B00_DEMO") -> None:
    path.write_text(
        "\n".join(
            [
                f"task_id: {task_id}",
                "title: Demo Task",
                "track: troubleshooting",
                "baseline: B00",
                "objective_template: investigate path issue",
                "required_inputs:",
                "  - id: attach_output_dir",
                "    question: provide output dir",
                "    required: true",
                "    reason: runtime attach target is required",
                "stages: [observe, analyze, act, verify]",
                "policy_by_stage:",
                "  observe: read_only",
                "  analyze: read_only",
                "  act: net_ops",
                "  verify: read_only",
                "canonical_request_templates:",
                "  - \"Attach to {attach_output_dir}; objective: {objective}\"",
                "fallback_playbooks:",
                "  - examples/agent-missions/playbooks/ts_b00_demo.yaml",
                "acceptance_checks:",
                "  - \"status == ok\"",
                "report_template: \"Task {task_id} completed with {status}\"",
            ]
        ),
        encoding="utf-8",
    )


def test_task_registry_load_and_filter(tmp_path: Path):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    _write_task(task_dir / "ts.yaml", task_id="TS_B00_A")
    _write_task(task_dir / "ts2.yaml", task_id="TS_B00_B")

    registry = TaskRegistry(task_dirs=[task_dir])
    all_tasks = registry.list_summary()
    assert len(all_tasks) == 2
    assert {row["task_id"] for row in all_tasks} == {"TS_B00_A", "TS_B00_B"}

    filtered = registry.list_summary(track="troubleshooting", baseline="B00")
    assert len(filtered) == 2


def test_task_registry_rejects_invalid_yaml(tmp_path: Path):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    (task_dir / "bad.yaml").write_text("task_id: BAD_ONLY\n", encoding="utf-8")

    with pytest.raises(Exception):
        TaskRegistry(task_dirs=[task_dir])

