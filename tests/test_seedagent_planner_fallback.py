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


def test_fallback_prefix_hijack_request_in_read_only_uses_observation_workflow():
    result = compile_fallback_plan(
        request_id="r4",
        request="Run a prefix hijack teaching demo and explain impact as simulation",
        workspace_name="lab1",
        attach_output_dir="/tmp/out",
        attach_name_regex=None,
        policy_profile="read_only",
        fallback_reason="llm validation failed",
    )
    parsed = yaml.safe_load(result.playbook_yaml)
    actions = [step.get("action") for step in parsed.get("steps", [])]
    assert "routing_bgp_summary" in actions
    assert "ops_exec" in actions
    assert "traceroute" in actions
    assert "bgp_announce_prefix" not in actions
    assert any("read_only" in warning for warning in result.warnings)


def test_fallback_prefix_hijack_request_in_net_ops_uses_live_workflow():
    result = compile_fallback_plan(
        request_id="r5",
        request="Execute prefix hijack on as151 for 10.150.0.0/24 and rollback after verification",
        workspace_name="lab1",
        attach_output_dir="/tmp/out",
        attach_name_regex=None,
        policy_profile="net_ops",
        fallback_reason="llm validation failed",
    )
    parsed = yaml.safe_load(result.playbook_yaml)
    actions = [step.get("action") for step in parsed.get("steps", [])]
    assert result.status == "ok"
    assert "bgp_announce_prefix" in actions
    assert "bgp_withdraw_prefix" in actions
    assert "sleep" in actions


def test_fallback_b29_fault_request_in_net_ops_uses_scoped_inject_and_reset():
    result = compile_fallback_plan(
        request_id="r6",
        request=(
            "Attach to B29 output; run baseline observation; execute controlled packet_loss "
            "injection on as150/router0; collect evidence; rollback fault and verify recovery."
        ),
        workspace_name="lab1",
        attach_output_dir="/tmp/out",
        attach_name_regex=None,
        policy_profile="net_ops",
        fallback_reason="llm validation failed",
    )
    parsed = yaml.safe_load(result.playbook_yaml)
    steps = parsed.get("steps", [])
    actions = [step.get("action") for step in steps]

    assert result.status == "ok"
    assert parsed["defaults"]["selector"] == {"node_id": ["as150/router0"]}
    assert actions.count("inject_fault") == 2
    assert any(step.get("action") == "inject_fault" and step.get("fault_type") == "reset" for step in steps)
    assert any(step.get("action") == "routing_bgp_summary" and step.get("selector", {}).get("asn") == [150] for step in steps)


def test_fallback_b29_mail_debug_request_uses_bounded_endpoint_scope():
    result = compile_fallback_plan(
        request_id="r7",
        request=(
            "Attach to B29 output; diagnose mail reachability from as151/host_0 to "
            "as202/dns-auth-gmail; inspect route and service logs; apply minimal operational fixes."
        ),
        workspace_name="lab1",
        attach_output_dir="/tmp/out",
        attach_name_regex=None,
        policy_profile="net_ops",
        fallback_reason="llm validation failed",
    )
    parsed = yaml.safe_load(result.playbook_yaml)
    actions = [step.get("action") for step in parsed.get("steps", [])]

    assert result.status == "ok"
    assert parsed["defaults"]["selector"] == {
        "node_id": ["as151/host_0", "as202/dns-auth-gmail"],
        "role": ["Host"],
    }
    assert "ops_logs" in actions
    assert "ops_exec" in actions
    assert "routing_bgp_summary" in actions
    assert "capture_evidence" not in actions


def test_fallback_b29_abuse_request_uses_scoped_containment_checks():
    result = compile_fallback_plan(
        request_id="r8",
        request=(
            "Attach to B29 output; investigate DNS and mail logs for abuse around domain gmail.com "
            "on as202/dns-auth-gmail; execute safe mitigation checks and verify post-action health."
        ),
        workspace_name="lab1",
        attach_output_dir="/tmp/out",
        attach_name_regex=None,
        policy_profile="net_ops",
        fallback_reason="llm validation failed",
    )
    parsed = yaml.safe_load(result.playbook_yaml)
    actions = [step.get("action") for step in parsed.get("steps", [])]

    assert result.status == "ok"
    assert parsed["defaults"]["selector"] == {
        "node_id": ["as202/dns-auth-gmail"],
    }
    assert actions[:4] == ["workspace_refresh", "inventory_list_nodes", "ops_logs", "ops_exec"]
    assert "routing_bgp_summary" in actions
    assert any("gmail.com" in note for note in result.notes)
