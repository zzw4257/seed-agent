from __future__ import annotations

import re
from typing import Any

import yaml


READ_ONLY_ALLOWED_ACTIONS = {
    "workspace_refresh",
    "inventory_list_nodes",
    "ops_logs",
    "routing_protocol_summary",
    "routing_looking_glass",
    "routing_bgp_summary",
    "ping",
    "traceroute",
    "capture_evidence",
    "pcap_capture",
    "sleep",
    "ops_exec",
}

_DANGEROUS_ACTIONS = {
    "inject_fault",
    "bgp_announce_prefix",
    "bgp_withdraw_prefix",
}

_DANGEROUS_COMMAND_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in [
        r"\bip\s+route\s+(add|del|replace)\b",
        r"\b(route\s+(add|del))\b",
        r"\b(ip\s+link\s+set\s+\S+\s+down)\b",
        r"\btc\s+qdisc\s+add\b",
        r"\bpkill\b",
        r"\bkill(all)?\b",
        r"\biptables\b",
        r"\bnft\b",
        r"\brm\s+-rf\b",
        r"\breboot\b",
        r"\bshutdown\b",
    ]
]

_SAFE_COMMAND_SNIPPETS = [
    "birdc show",
    "vtysh -c 'show",
    'vtysh -c "show',
    "ip route",
    "ip addr",
    "ip neigh",
    "ss -",
    "netstat -",
    "ping -c",
    "traceroute",
    "tracepath",
    "ps aux",
    "tail -",
    "dmesg",
    "cat ",
    "ls ",
    "echo ",
    "uname",
    "whoami",
]


def resolve_policy_profile(policy_profile: str | None) -> str:
    profile = str(policy_profile or "read_only").strip().lower()
    if profile in {"read_only", "net_ops", "danger"}:
        return profile
    return "read_only"


def allowed_actions_for_profile(policy_profile: str | None) -> set[str]:
    profile = resolve_policy_profile(policy_profile)
    if profile == "read_only":
        return set(READ_ONLY_ALLOWED_ACTIONS)
    if profile == "net_ops":
        return {
            *READ_ONLY_ALLOWED_ACTIONS,
            "inject_fault",
            "bgp_announce_prefix",
            "bgp_withdraw_prefix",
        }
    # danger
    return {
        *READ_ONLY_ALLOWED_ACTIONS,
        "inject_fault",
        "bgp_announce_prefix",
        "bgp_withdraw_prefix",
        "ops_exec",
        "ops_logs",
        "routing_protocol_summary",
        "routing_looking_glass",
        "routing_bgp_summary",
    }


def evaluate_command_policy(command: str, policy_profile: str | None = "read_only") -> tuple[bool, str, bool]:
    """Return (allowed, reason, requires_confirmation)."""

    profile = resolve_policy_profile(policy_profile)
    cmd = str(command or "").strip()
    cmd_l = cmd.lower()
    if not cmd:
        return False, "empty command", False

    if profile == "danger":
        return True, "danger profile allows command with confirmation", True

    for pattern in _DANGEROUS_COMMAND_PATTERNS:
        if pattern.search(cmd_l):
            if profile == "net_ops":
                return True, "allowed by net_ops profile", True
            return False, f"blocked dangerous command pattern: {pattern.pattern}", False

    if profile == "net_ops":
        return True, "allowed by net_ops profile", False

    # read_only profile: allow only safe diagnostics/observation commands.
    if any(snippet in cmd_l for snippet in _SAFE_COMMAND_SNIPPETS):
        return True, "allowed read-only diagnostic command", False

    return False, "command not in read-only allowlist", False


def check_playbook_policy(playbook_yaml: str, policy_profile: str | None = "read_only") -> dict[str, Any]:
    """Evaluate whether a playbook is allowed by a policy profile."""

    profile = resolve_policy_profile(policy_profile)
    reasons: list[str] = []
    requires_confirmation = False
    actions_checked: list[str] = []
    allowed_actions = allowed_actions_for_profile(profile)

    try:
        parsed = yaml.safe_load(playbook_yaml) or {}
    except Exception as exc:
        return {
            "allowed": False,
            "policy_profile": profile,
            "blocked_reasons": [f"invalid YAML: {exc}"],
            "requires_confirmation": False,
            "actions_checked": [],
        }

    steps = parsed.get("steps") if isinstance(parsed, dict) else None
    if not isinstance(steps, list):
        return {
            "allowed": False,
            "policy_profile": profile,
            "blocked_reasons": ["playbook.steps must be a list"],
            "requires_confirmation": False,
            "actions_checked": [],
        }

    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            reasons.append(f"step[{index}] is not a mapping")
            continue

        action = str(step.get("action") or "").strip()
        actions_checked.append(action)

        if not action:
            reasons.append(f"step[{index}] missing action")
            continue

        if action in _DANGEROUS_ACTIONS and profile == "read_only":
            reasons.append(f"step[{index}] action '{action}' is blocked by read_only policy")
            continue

        if action not in allowed_actions:
            reasons.append(f"step[{index}] action '{action}' is not allowed for profile '{profile}'")
            continue

        if action == "ops_exec":
            command = str(step.get("command") or "").strip()
            allowed, reason, command_requires_confirmation = evaluate_command_policy(command, profile)
            requires_confirmation = requires_confirmation or command_requires_confirmation
            if not allowed:
                reasons.append(f"step[{index}] ops_exec blocked: {reason}")

    return {
        "allowed": len(reasons) == 0,
        "policy_profile": profile,
        "blocked_reasons": reasons,
        "requires_confirmation": requires_confirmation,
        "actions_checked": actions_checked,
    }
