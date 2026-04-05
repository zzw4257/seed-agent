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
                "scenario_class: Diagnosis / Maintenance",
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
                "scale_hints: [small, medium]",
                "rollback_required: true",
                "evidence_requirements:",
                "  - bgp summary",
                "  - post-check verification",
                "skill_patterns:",
                "  - attach-and-scan",
                "  - bgp-health-triage",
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
    assert all(row["scenario_class"] == "Diagnosis / Maintenance" for row in all_tasks)
    assert all(row["rollback_required"] is True for row in all_tasks)
    assert all("bgp summary" in row["evidence_requirements"] for row in all_tasks)
    assert all("attach-and-scan" in row["skill_patterns"] for row in all_tasks)

    filtered = registry.list_summary(track="troubleshooting", baseline="B00")
    assert len(filtered) == 2


def test_task_registry_rejects_invalid_yaml(tmp_path: Path):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    (task_dir / "bad.yaml").write_text("task_id: BAD_ONLY\n", encoding="utf-8")

    with pytest.raises(Exception):
        TaskRegistry(task_dirs=[task_dir])


def test_task_registry_unknown_filters_fall_back_to_all(tmp_path: Path):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    _write_task(task_dir / "mail.yaml", task_id="TS_B29_MAIL_REACHABILITY_DEBUG")

    registry = TaskRegistry(task_dirs=[task_dir])
    rows = registry.list_summary(track="model-in-the-loop", baseline="unknown")
    assert len(rows) == 1
    assert rows[0]["task_id"] == "TS_B29_MAIL_REACHABILITY_DEBUG"


def test_task_registry_resolve_fuzzy_match(tmp_path: Path):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    _write_task(task_dir / "mail.yaml", task_id="TS_B29_MAIL_REACHABILITY_DEBUG")

    registry = TaskRegistry(task_dirs=[task_dir])
    task = registry.resolve(
        "b29_email_dns_troubleshoot",
        hint_text="debug live B29 email reachability on the attached network",
    )
    assert task.task_id == "TS_B29_MAIL_REACHABILITY_DEBUG"
