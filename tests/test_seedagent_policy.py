import textwrap

from seedagent_mcp.policy import check_playbook_policy, evaluate_command_policy


def test_read_only_command_policy_allows_diagnostics():
    allowed, reason, requires_confirmation = evaluate_command_policy("birdc show protocols", "read_only")
    assert allowed is True
    assert "allowed" in reason
    assert requires_confirmation is False


def test_read_only_command_policy_allows_vtysh_show_diagnostics():
    allowed, reason, requires_confirmation = evaluate_command_policy("vtysh -c 'show bgp summary'", "read_only")
    assert allowed is True
    assert "allowed" in reason
    assert requires_confirmation is False


def test_read_only_command_policy_blocks_route_mutation():
    allowed, reason, _ = evaluate_command_policy("ip route add 10.0.0.0/24 via 10.0.0.1", "read_only")
    assert allowed is False
    assert "blocked" in reason


def test_playbook_policy_blocks_inject_fault_in_read_only():
    playbook = textwrap.dedent(
        """
        version: 1
        name: risky
        defaults:
          selector: {}
        steps:
          - action: inject_fault
            id: fail
            fault_type: disconnect
        """
    )
    result = check_playbook_policy(playbook, "read_only")
    assert result["allowed"] is False
    assert any("inject_fault" in reason for reason in result["blocked_reasons"])


def test_playbook_policy_allows_bgp_summary_in_read_only():
    playbook = textwrap.dedent(
        """
        version: 1
        name: safe
        defaults:
          selector: {}
        steps:
          - action: workspace_refresh
            id: refresh
          - action: routing_bgp_summary
            id: bgp
        """
    )
    result = check_playbook_policy(playbook, "read_only")
    assert result["allowed"] is True


def test_playbook_policy_blocks_bgp_hijack_actions_in_read_only():
    playbook = textwrap.dedent(
        """
        version: 1
        name: hijack
        defaults:
          selector: {}
        steps:
          - action: bgp_announce_prefix
            id: hijack
            prefix: 10.150.0.0/24
        """
    )
    result = check_playbook_policy(playbook, "read_only")
    assert result["allowed"] is False
    assert any("bgp_announce_prefix" in reason for reason in result["blocked_reasons"])


def test_playbook_policy_allows_bgp_hijack_actions_in_net_ops():
    playbook = textwrap.dedent(
        """
        version: 1
        name: hijack
        defaults:
          selector:
            asn: [151]
            role: [BorderRouter]
        steps:
          - action: bgp_announce_prefix
            id: hijack
            prefix: 10.150.0.0/24
          - action: bgp_withdraw_prefix
            id: rollback
            prefix: 10.150.0.0/24
        """
    )
    result = check_playbook_policy(playbook, "net_ops")
    assert result["allowed"] is True
