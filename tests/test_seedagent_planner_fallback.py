import yaml

from seedagent_mcp.planner_fallback import compile_fallback_plan


def test_fallback_requests_missing_attach_details_returns_needs_input():
    result = compile_fallback_plan(
        request_id="r1",
        request="Attach to running network and summarize BGP",
        workspace_name="lab1",
        attach_output_dir=None,
        attach_name_regex=None,
        policy_profile="read_only",
        fallback_reason="llm failed",
    )
    assert result.status == "needs_input"
    assert any("attach" in warning.lower() for warning in result.warnings)


def test_fallback_with_output_dir_generates_compose_attach():
    result = compile_fallback_plan(
        request_id="r2",
        request="Attach and check inventory",
        workspace_name="lab2",
        attach_output_dir="/tmp/out",
        attach_name_regex=None,
        policy_profile="read_only",
        fallback_reason=None,
    )
    assert result.status == "ok"
    assert result.workspace is not None
    assert result.workspace.attach is not None
    assert result.workspace.attach.type == "compose"


def test_fallback_pcap_request_contains_pcap_step():
    result = compile_fallback_plan(
        request_id="r3",
        request="capture pcap on routers",
        workspace_name="lab1",
        attach_output_dir="/tmp/out",
        attach_name_regex=None,
        policy_profile="read_only",
        fallback_reason="llm parse error",
    )
    parsed = yaml.safe_load(result.playbook_yaml)
    actions = [step.get("action") for step in parsed.get("steps", [])]
    assert "pcap_capture" in actions
