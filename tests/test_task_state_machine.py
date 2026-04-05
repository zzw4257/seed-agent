from pathlib import Path

from task_engine.orchestrator import TaskOrchestrator
from task_engine.registry import TaskRegistry
from task_engine.session_store import TaskSessionStore


def _write_task(path: Path) -> None:
    path.write_text(
        "\n".join(
            [
                "task_id: TS_B00_BGP_FLAP_ROOTCAUSE",
                "title: BGP Flap Rootcause",
                "track: troubleshooting",
                "baseline: B00",
                "objective_template: find flap rootcause",
                "required_inputs:",
                "  - id: attach_output_dir",
                "    question: provide running output dir",
                "    required: true",
                "    reason: required for online diagnostics",
                "  - id: suspect_router",
                "    question: provide suspect router",
                "    required: true",
                "    reason: focus diagnostics",
                "stages: [observe, analyze, act, verify]",
                "policy_by_stage:",
                "  observe: read_only",
                "  analyze: read_only",
                "  act: net_ops",
                "  verify: read_only",
                "canonical_request_templates:",
                "  - \"Attach to {attach_output_dir}; diagnose BGP flap around {suspect_router}; summarize breakpoints.\"",
                "fallback_playbooks:",
                "  - examples/agent-missions/playbooks/ts_b00_bgp_flap_rootcause.yaml",
                "acceptance_checks:",
                "  - \"status == ok\"",
                "report_template: \"Task {task_id} status {status}\"",
            ]
        ),
        encoding="utf-8",
    )


def _meta(tool: str) -> dict:
    return {
        "canonical_tool": tool,
        "deprecated_alias_used": False,
        "deprecations": [],
    }


def test_task_state_machine_flow(tmp_path: Path):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    _write_task(task_dir / "task.yaml")

    calls = []

    def fake_run_ops(**kwargs):
        calls.append(kwargs)
        return {
            "request_id": "run-1",
            "status": "ok",
            "warnings": [],
            "errors": [],
            "compiled_plan": {"planner_mode": "llm_primary", "fallback_used": False},
            "summary": {
                "workspace_id": "ws1",
                "job_id": "job1",
                "job_status": "succeeded",
                "artifact_count": 2,
                "downloaded_count": 0,
            },
        }

    orchestrator = TaskOrchestrator(
        registry=TaskRegistry(task_dirs=[task_dir]),
        store=TaskSessionStore(db_path=tmp_path / "sessions.db"),
        run_ops_callable=fake_run_ops,
    )

    begin = orchestrator.task_begin(
        task_id="TS_B00_BGP_FLAP_ROOTCAUSE",
        objective="please attach and locate bgp flap",
        workspace_name="lab1",
        attach_output_dir=None,
        attach_name_regex=None,
        context_json="{}",
        response_meta=_meta("seed_agent_task_begin"),
    )
    assert begin["status"] == "needs_input"
    session_id = begin["session"]["session_id"]

    reply = orchestrator.task_reply(
        session_id=session_id,
        answers_json='{"attach_output_dir":"examples/internet/B00_mini_internet/output","suspect_router":"as2/r2"}',
        response_meta=_meta("seed_agent_task_reply"),
    )
    assert reply["status"] == "awaiting_confirmation"

    execute_wait = orchestrator.task_execute(
        session_id=session_id,
        approval_token=None,
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        response_meta=_meta("seed_agent_task_execute"),
    )
    assert execute_wait["status"] == "awaiting_confirmation"

    execute_ok = orchestrator.task_execute(
        session_id=session_id,
        approval_token="YES_RUN_DYNAMIC_FAULTS",
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        response_meta=_meta("seed_agent_task_execute"),
    )
    assert execute_ok["status"] == "ok"
    assert calls
    assert execute_ok["execution"]["summary"]["job_status"] == "succeeded"

    status = orchestrator.task_status(
        session_id=session_id,
        response_meta=_meta("seed_agent_task_status"),
    )
    assert status["status"] == "ok"
    assert status["execution"]["execution_refs"]["job_id"] == "job1"
    assert status["execution"]["execution_refs"]["summary"]["artifact_count"] == 2
    assert status["report_summary"]["job_status"] == "succeeded"
    assert status["report_summary"]["planner_mode"] == "llm_primary"


def test_render_request_appends_unreferenced_structured_inputs(tmp_path: Path):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    _write_task(task_dir / "task.yaml")

    captured = {}

    def fake_run_ops(**kwargs):
        captured.update(kwargs)
        return {
            "request_id": "run-2",
            "status": "ok",
            "warnings": [],
            "errors": [],
            "compiled_plan": {"planner_mode": "template_fallback", "fallback_used": True},
            "summary": {"job_id": "job2", "job_status": "succeeded"},
        }

    orchestrator = TaskOrchestrator(
        registry=TaskRegistry(task_dirs=[task_dir]),
        store=TaskSessionStore(db_path=tmp_path / "sessions.db"),
        run_ops_callable=fake_run_ops,
    )

    begin = orchestrator.task_begin(
        task_id="TS_B00_BGP_FLAP_ROOTCAUSE",
        objective="please attach and locate bgp flap",
        workspace_name="lab1",
        attach_output_dir="examples/internet/B00_mini_internet/output",
        attach_name_regex=None,
        context_json='{"suspect_router":"as2/r2","suspected_domain":"gmail.com"}',
        response_meta=_meta("seed_agent_task_begin"),
    )

    execute_ok = orchestrator.task_execute(
        session_id=begin["session"]["session_id"],
        approval_token="YES_RUN_DYNAMIC_FAULTS",
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        response_meta=_meta("seed_agent_task_execute"),
    )

    assert execute_ok["status"] == "ok"
    assert "as2/r2" in captured["request"]
    assert "suspected_domain=gmail.com" in captured["request"]
