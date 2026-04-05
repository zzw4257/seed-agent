from __future__ import annotations

import ipaddress
import os
import re
from typing import Any

import yaml

from .models import CompiledPlanResponse, WorkspaceAttachHint, WorkspacePlan


_ATTACH_HINTS = (
    "attach",
    "take over",
    "takeover",
    "adopt",
    "接管",
    "运行中",
    "already running",
)

_HIJACK_SIM_HINTS = (
    "hijack",
    "prefix hijack",
    "bgp hijack",
    "route hijack",
    "prefix takeover",
    "前缀劫持",
    "路由劫持",
    "劫持",
)

_FAULT_HINTS = (
    "fault",
    "disturbance",
    "ablation",
    "packet loss",
    "packet-loss",
    "packet_loss",
    "latency",
    "delay",
    "丢包",
    "时延",
    "故障",
)

_MAIL_DEBUG_HINTS = (
    "mail reachability",
    "mail debug",
    "email reachability",
    "smtp",
    "service reachability",
    "邮件可达",
    "mail logs",
)

_ABUSE_HINTS = (
    "abuse",
    "phishing",
    "suspicious mail",
    "containment",
    "dns/mail abuse",
    "social engineering",
    "triage",
    "滥用",
    "钓鱼",
)


def _request_has_any(request: str, candidates: tuple[str, ...]) -> bool:
    req = request.lower()
    return any(keyword in req for keyword in candidates)


def _is_prefix_hijack_request(request: str) -> bool:
    return _request_has_any(request, _HIJACK_SIM_HINTS)


_PREFIX_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}/\d{1,2}\b")
_ATTACKER_ASN_RE = re.compile(r"\b(?:as|asn)\s*([0-9]{1,6})\b", re.IGNORECASE)
_NODE_ID_RE = re.compile(r"\bas(?P<asn>[0-9]{1,6})/(?P<node>[A-Za-z0-9._-]+)\b", re.IGNORECASE)
_DOMAIN_RE = re.compile(r"\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")

_SERVICE_DEBUG_COMMAND = (
    "sh -lc '"
    "echo ===NODE===; hostname; "
    "echo ===ROUTE===; ip route 2>/dev/null || route -n 2>/dev/null || true; "
    "echo ===LISTEN===; ss -tulpn 2>/dev/null || netstat -tulpn 2>/dev/null || true; "
    "echo ===RESOLV===; cat /etc/resolv.conf 2>/dev/null || true; "
    "echo ===RECENT_SYSLOG===; tail -n 60 /var/log/syslog 2>/dev/null || true'"
)

_ABUSE_CHECK_COMMAND = (
    "sh -lc '"
    "echo ===NODE===; hostname; "
    "echo ===PROC===; ps aux; "
    "echo ===LISTEN===; ss -tulpn 2>/dev/null || netstat -tulpn 2>/dev/null || true; "
    "echo ===MAILLOG===; tail -n 80 /var/log/mail.log 2>/dev/null || true; "
    "echo ===SYSLOG===; tail -n 80 /var/log/syslog 2>/dev/null || true; "
    "echo ===DNSLOG===; tail -n 80 /var/log/named/named.log 2>/dev/null || true'"
)


def _extract_prefix(request: str) -> str | None:
    match = _PREFIX_RE.search(request or "")
    if not match:
        return None
    candidate = match.group(0)
    try:
        return str(ipaddress.ip_network(candidate, strict=False))
    except Exception:
        return None


def _extract_attacker_asn(request: str) -> int | None:
    match = _ATTACKER_ASN_RE.search(request or "")
    if not match:
        return None
    try:
        return int(match.group(1))
    except Exception:
        return None


def _normalized_policy(policy_profile: str) -> str:
    return str(policy_profile or "read_only").strip().lower()


def _extract_node_ids(request: str) -> list[str]:
    seen: set[str] = set()
    node_ids: list[str] = []
    for match in _NODE_ID_RE.finditer(request or ""):
        node_id = f"as{int(match.group('asn'))}/{match.group('node')}"
        if node_id not in seen:
            seen.add(node_id)
            node_ids.append(node_id)
    return node_ids


def _selector_for_node_id(node_id: str | None) -> dict[str, Any]:
    if not node_id:
        return {}
    match = _NODE_ID_RE.fullmatch(str(node_id).strip())
    if not match:
        return {}
    return {"node_id": [f"as{int(match.group('asn'))}/{match.group('node')}"]}


def _combined_selector(node_ids: list[str]) -> dict[str, Any]:
    normalized: list[str] = []
    for node_id in node_ids:
        selector = _selector_for_node_id(node_id)
        for current in selector.get("node_id", []):
            current_s = str(current)
            if current_s not in normalized:
                normalized.append(current_s)

    combined: dict[str, Any] = {}
    if normalized:
        combined["node_id"] = normalized
    return combined


def _router_selector_for_nodes(node_ids: list[str]) -> dict[str, Any]:
    asns: list[int] = []
    for node_id in node_ids:
        match = _NODE_ID_RE.fullmatch(str(node_id).strip())
        if not match:
            continue
        asn = int(match.group("asn"))
        if asn not in asns:
            asns.append(asn)

    selector: dict[str, Any] = {}
    if asns:
        selector["asn"] = asns
    selector["role"] = ["BorderRouter", "Router", "Route Server"]
    return selector


def _extract_domain(request: str) -> str | None:
    req = request or ""
    match = re.search(r"\bdomain\s+([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", req, re.IGNORECASE)
    if match:
        return match.group(1).lower()
    for candidate in _DOMAIN_RE.findall(req):
        value = candidate.lower()
        if "/" not in value:
            return value
    return None


def _extract_fault_type(request: str) -> str:
    req = (request or "").lower()
    if "latency" in req or "delay" in req or "时延" in req:
        return "latency"
    if "bandwidth" in req:
        return "bandwidth"
    if "disconnect" in req:
        return "disconnect"
    return "packet_loss"


def _fault_params(fault_type: str) -> str:
    if fault_type == "latency":
        return "120"
    if fault_type == "bandwidth":
        return "5mbit"
    if fault_type == "disconnect":
        return "eth0"
    return "15"


def _prefix_probe_ip(prefix: str) -> str:
    try:
        net = ipaddress.ip_network(prefix, strict=False)
        for host in net.hosts():
            return str(host)
    except Exception:
        pass
    return "1.1.1.1"


def _build_workspace_plan(
    *,
    workspace_name: str,
    attach_output_dir: str | None,
    attach_name_regex: str | None,
) -> WorkspacePlan:
    attach = None
    if attach_output_dir:
        attach = WorkspaceAttachHint(type="compose", output_dir=os.path.abspath(str(attach_output_dir)))
    elif attach_name_regex:
        attach = WorkspaceAttachHint(type="labels", name_regex=str(attach_name_regex))
    return WorkspacePlan(name=workspace_name or "lab1", attach=attach)


def _build_playbook(request: str, policy_profile: str) -> tuple[str, list[str], list[str]]:
    req = request.lower()
    profile = _normalized_policy(policy_profile)
    notes: list[str] = []
    missing_inputs: list[str] = []

    defaults: dict[str, Any] = {
        "selector": {},
        "timeout_seconds": 20,
        "parallelism": 20,
        "max_output_chars": 8000,
    }

    if "router" in req or "bgp" in req:
        defaults["selector"] = {"role": ["BorderRouter", "Router"]}

    steps: list[dict[str, Any]] = [
        {
            "action": "workspace_refresh",
            "id": "refresh",
            "save_as": "refresh",
        }
    ]

    if _is_prefix_hijack_request(request):
        if profile == "read_only":
            defaults["selector"] = {"role": ["Route Server", "BorderRouter", "Router"]}
            steps.append(
                {
                    "action": "routing_bgp_summary",
                    "id": "bgp_baseline",
                    "save_as": "bgp_baseline",
                }
            )
            steps.append(
                {
                    "action": "ops_exec",
                    "id": "route_snapshot",
                    "command": "birdc 'show route' 2>/dev/null || echo 'No BIRD route table'",
                    "save_as": "route_snapshot",
                }
            )
            steps.append(
                {
                    "action": "ops_exec",
                    "id": "protocol_snapshot",
                    "command": "birdc show protocols 2>/dev/null || echo 'No BIRD protocol status'",
                    "save_as": "protocol_snapshot",
                }
            )
            steps.append(
                {
                    "action": "traceroute",
                    "id": "trace_reference",
                    "dst": "1.1.1.1",
                    "save_as": "trace_reference",
                }
            )
            notes.append("Read-only policy: fallback kept hijack workflow in observation mode.")
        else:
            hijack_prefix = _extract_prefix(request)
            attacker_asn = _extract_attacker_asn(request)
            if not hijack_prefix:
                missing_inputs.append("prefix")
                hijack_prefix = "10.0.0.0/24"
            if attacker_asn is None:
                missing_inputs.append("attacker_asn")
            selector: dict[str, Any] = {"role": ["BorderRouter", "Router"]}
            if attacker_asn is not None:
                selector["asn"] = [attacker_asn]
            defaults["selector"] = selector
            protocol_id = f"seedops_hijack_{hijack_prefix.replace('/', '_').replace('.', '_')}"

            steps.append(
                {
                    "action": "routing_bgp_summary",
                    "id": "bgp_before",
                    "save_as": "bgp_before",
                }
            )
            steps.append(
                {
                    "action": "bgp_announce_prefix",
                    "id": "announce_hijack",
                    "prefix": hijack_prefix,
                    "table": "t_direct",
                    "protocol_id": protocol_id,
                    "save_as": "hijack_announce",
                }
            )
            steps.append(
                {
                    "action": "sleep",
                    "id": "propagation_wait",
                    "seconds": 3,
                }
            )
            steps.append(
                {
                    "action": "routing_bgp_summary",
                    "id": "bgp_during",
                    "save_as": "bgp_during",
                }
            )
            steps.append(
                {
                    "action": "traceroute",
                    "id": "trace_during",
                    "dst": _prefix_probe_ip(hijack_prefix),
                    "save_as": "trace_during",
                }
            )
            steps.append(
                {
                    "action": "bgp_withdraw_prefix",
                    "id": "withdraw_hijack",
                    "prefix": hijack_prefix,
                    "table": "t_direct",
                    "protocol_id": protocol_id,
                    "save_as": "hijack_withdraw",
                    "on_error": "continue",
                }
            )
            steps.append(
                {
                    "action": "sleep",
                    "id": "rollback_wait",
                    "seconds": 2,
                    "on_error": "continue",
                }
            )
            steps.append(
                {
                    "action": "routing_bgp_summary",
                    "id": "bgp_after",
                    "save_as": "bgp_after",
                    "on_error": "continue",
                }
            )
            notes.append("Fallback selected live prefix-hijack workflow for net_ops/danger.")
            notes.append("Workflow includes announce, observe, rollback, and post-check.")
    elif _request_has_any(request, _FAULT_HINTS):
        target_nodes = _extract_node_ids(request)
        target_selector = _selector_for_node_id(target_nodes[0] if target_nodes else None)
        if not target_selector:
            missing_inputs.append("fault_target")
            target_selector = {"role": ["BorderRouter", "Router"]}
            notes.append("No explicit fault target found; using router-scoped selector.")
        router_selector = _router_selector_for_nodes(target_nodes) if target_nodes else {"role": ["BorderRouter", "Router"]}
        fault_type = _extract_fault_type(request)
        defaults["selector"] = target_selector
        steps.append(
            {
                "action": "inventory_list_nodes",
                "id": "target_inventory",
                "save_as": "target_inventory",
            }
        )
        steps.append(
            {
                "action": "routing_bgp_summary",
                "id": "baseline_bgp",
                "selector": router_selector,
                "save_as": "baseline_bgp",
            }
        )
        steps.append(
            {
                "action": "ops_logs",
                "id": "baseline_logs",
                "tail": 120,
                "since_seconds": 900,
                "save_as": "baseline_logs",
            }
        )
        if profile == "read_only":
            notes.append("Read-only policy: fault request reduced to observation-only diagnostics.")
        else:
            steps.extend(
                [
                    {
                        "action": "inject_fault",
                        "id": "inject_disturbance",
                        "fault_type": fault_type,
                        "params": _fault_params(fault_type),
                        "interface": "auto",
                        "save_as": "fault_apply",
                    },
                    {
                        "action": "sleep",
                        "id": "disturbance_wait",
                        "seconds": 3,
                    },
                    {
                        "action": "routing_bgp_summary",
                        "id": "during_bgp",
                        "selector": router_selector,
                        "save_as": "during_bgp",
                    },
                    {
                        "action": "ops_logs",
                        "id": "during_logs",
                        "tail": 120,
                        "since_seconds": 300,
                        "save_as": "during_logs",
                    },
                    {
                        "action": "inject_fault",
                        "id": "rollback_disturbance",
                        "fault_type": "reset",
                        "interface": "auto",
                        "save_as": "fault_reset",
                        "on_error": "continue",
                    },
                    {
                        "action": "sleep",
                        "id": "rollback_wait",
                        "seconds": 2,
                        "on_error": "continue",
                    },
                    {
                        "action": "routing_bgp_summary",
                        "id": "post_rollback_bgp",
                        "selector": router_selector,
                        "save_as": "post_rollback_bgp",
                        "on_error": "continue",
                    },
                    {
                        "action": "ops_logs",
                        "id": "post_rollback_logs",
                        "tail": 120,
                        "since_seconds": 300,
                        "save_as": "post_rollback_logs",
                        "on_error": "continue",
                    },
                ]
            )
            notes.append("Fallback selected scoped fault-inject, observe, rollback, and verify workflow.")
    elif _request_has_any(request, _ABUSE_HINTS):
        suspected_domain = _extract_domain(request)
        focus_nodes = _extract_node_ids(request)
        focus_selector = _selector_for_node_id(focus_nodes[0] if focus_nodes else None)
        if not suspected_domain:
            missing_inputs.append("suspected_domain")
        if not focus_selector:
            focus_selector = {"role": ["Host"], "node_name": ["dns-auth-gmail"]}
            notes.append("No explicit suspected node found; using bounded DNS/mail authority scope.")
        defaults["selector"] = focus_selector
        router_selector = _router_selector_for_nodes(focus_nodes) if focus_nodes else {"role": ["BorderRouter", "Router"]}
        steps.extend(
            [
                {
                    "action": "inventory_list_nodes",
                    "id": "focus_inventory",
                    "save_as": "focus_inventory",
                },
                {
                    "action": "ops_logs",
                    "id": "abuse_logs",
                    "tail": 160,
                    "since_seconds": 1800,
                    "save_as": "abuse_logs",
                },
            ]
        )
        if profile != "read_only":
            steps.append(
                {
                    "action": "ops_exec",
                    "id": "containment_probe",
                    "command": _ABUSE_CHECK_COMMAND,
                    "save_as": "containment_probe",
                }
            )
        steps.append(
            {
                "action": "routing_bgp_summary",
                "id": "route_context",
                "selector": router_selector,
                "save_as": "route_context",
            }
        )
        if profile != "read_only":
            steps.append(
                {
                    "action": "ops_logs",
                    "id": "post_action_logs",
                    "tail": 120,
                    "since_seconds": 300,
                    "save_as": "post_action_logs",
                    "on_error": "continue",
                }
            )
            notes.append("Fallback selected scoped abuse triage with bounded containment checks.")
        else:
            notes.append("Read-only policy: abuse response reduced to diagnostics-only triage.")
        if suspected_domain:
            notes.append(f"Investigation scoped around domain {suspected_domain}.")
    elif _request_has_any(request, _MAIL_DEBUG_HINTS):
        endpoints = _extract_node_ids(request)
        if len(endpoints) < 2:
            if len(endpoints) < 1:
                missing_inputs.append("source_node")
            missing_inputs.append("destination_node")
        endpoint_selector = _combined_selector(endpoints[:2])
        router_selector = _router_selector_for_nodes(endpoints[:2]) if endpoints else {"role": ["BorderRouter", "Router"]}
        if endpoint_selector:
            endpoint_selector["role"] = ["Host"]
            defaults["selector"] = endpoint_selector
        else:
            defaults["selector"] = {"role": ["Host"], "node_name": ["host_0"]}
        steps.extend(
            [
                {
                    "action": "inventory_list_nodes",
                    "id": "endpoint_inventory",
                    "save_as": "endpoint_inventory",
                },
                {
                    "action": "ops_logs",
                    "id": "endpoint_logs",
                    "tail": 120,
                    "since_seconds": 900,
                    "save_as": "endpoint_logs",
                },
            ]
        )
        if profile != "read_only":
            steps.append(
                {
                    "action": "ops_exec",
                    "id": "endpoint_probe",
                    "command": _SERVICE_DEBUG_COMMAND,
                    "save_as": "endpoint_probe",
                }
            )
        steps.append(
            {
                "action": "routing_bgp_summary",
                "id": "route_context",
                "selector": router_selector,
                "save_as": "route_context",
            }
        )
        if profile != "read_only":
            steps.append(
                {
                    "action": "ops_exec",
                    "id": "post_check",
                    "command": _SERVICE_DEBUG_COMMAND,
                    "save_as": "post_check",
                    "on_error": "continue",
                }
            )
            notes.append("Fallback selected endpoint-scoped service triage with bounded runtime checks.")
        else:
            notes.append("Read-only policy: mail debug request reduced to routing/log diagnostics.")
    elif "pcap" in req or "抓包" in req:
        steps.append(
            {
                "action": "pcap_capture",
                "id": "pcap",
                "duration_seconds": 10,
                "interface": "any",
                "save_as": "pcap_capture",
            }
        )
        notes.append("Fallback selected pcap capture workflow.")
    elif "evidence" in req or "forensic" in req or "取证" in req:
        steps.append(
            {
                "action": "capture_evidence",
                "id": "evidence",
                "evidence_type": "full",
                "save_as": "evidence",
            }
        )
        notes.append("Fallback selected evidence capture workflow.")
    elif "log" in req or "日志" in req:
        steps.append(
            {
                "action": "ops_logs",
                "id": "logs",
                "tail": 200,
                "save_as": "logs",
            }
        )
        notes.append("Fallback selected logs workflow.")
    elif "inventory" in req or "list nodes" in req or "节点" in req:
        steps.append(
            {
                "action": "inventory_list_nodes",
                "id": "nodes",
                "save_as": "inventory",
            }
        )
        notes.append("Fallback selected inventory workflow.")
    else:
        steps.append(
            {
                "action": "routing_bgp_summary",
                "id": "bgp",
                "save_as": "bgp_summary",
            }
        )
        notes.append("Fallback selected BGP summary workflow.")

    if "ping" in req:
        steps.append(
            {
                "action": "ping",
                "id": "ping",
                "dst": "1.1.1.1",
                "count": 2,
                "save_as": "ping",
            }
        )
        notes.append("Fallback added ping diagnostic step.")

    if "traceroute" in req or "trace" in req:
        steps.append(
            {
                "action": "traceroute",
                "id": "trace",
                "dst": "1.1.1.1",
                "save_as": "trace",
            }
        )
        notes.append("Fallback added traceroute diagnostic step.")

    playbook = {
        "version": 1,
        "name": "seedagent_fallback",
        "defaults": defaults,
        "steps": steps,
    }
    yaml_text = yaml.safe_dump(playbook, sort_keys=False, allow_unicode=True)
    return yaml_text, notes, missing_inputs


def compile_fallback_plan(
    *,
    request_id: str,
    request: str,
    workspace_name: str,
    attach_output_dir: str | None,
    attach_name_regex: str | None,
    policy_profile: str,
    fallback_reason: str | None = None,
) -> CompiledPlanResponse:
    """Compile a deterministic plan without relying on the LLM."""

    profile = _normalized_policy(policy_profile)
    workspace = _build_workspace_plan(
        workspace_name=workspace_name,
        attach_output_dir=attach_output_dir,
        attach_name_regex=attach_name_regex,
    )
    playbook_yaml, notes, missing_inputs = _build_playbook(request, policy_profile)
    warnings: list[str] = []

    if fallback_reason:
        notes.append(f"Fallback reason: {fallback_reason}")

    if _is_prefix_hijack_request(request):
        if profile == "read_only":
            warnings.append("Prefix hijacking intent detected under read_only; switched to observation-only workflow.")
            notes.append("Use net_ops policy to execute live hijack/rollback actions.")
        else:
            notes.append("Live hijack mode enabled by elevated policy profile.")
    elif _request_has_any(request, _FAULT_HINTS) and profile == "read_only":
        warnings.append("Fault injection intent detected under read_only; switched to observation-only workflow.")
        notes.append("Use net_ops policy to execute inject_fault and rollback steps.")
    elif _request_has_any(request, _MAIL_DEBUG_HINTS) and profile == "read_only":
        warnings.append("Mail/service remediation intent detected under read_only; switched to diagnostics-only workflow.")
        notes.append("Use net_ops policy to run bounded endpoint probes.")
    elif _request_has_any(request, _ABUSE_HINTS) and profile == "read_only":
        warnings.append("Abuse response intent detected under read_only; switched to diagnostics-only triage.")
        notes.append("Use net_ops policy to run bounded containment checks.")

    status = "ok"
    if _request_has_any(request, _ATTACH_HINTS) and workspace.attach is None:
        status = "needs_input"
        warnings.append("Attach intent detected but no attach_output_dir or attach_name_regex was provided.")
        notes.append("Provide attach_output_dir or attach_name_regex to execute against a running network.")
    if missing_inputs:
        status = "needs_input"
        if "prefix" in missing_inputs:
            warnings.append("Prefix hijack execution requires target prefix (e.g., 10.150.0.0/24) in request.")
        if "attacker_asn" in missing_inputs:
            warnings.append("Prefix hijack execution requires attacker ASN in request (e.g., 'as151').")
        if "fault_target" in missing_inputs:
            warnings.append("Fault injection execution requires explicit fault target (e.g., 'as150/router0').")
        if "source_node" in missing_inputs:
            warnings.append("Mail reachability execution requires explicit source node (e.g., 'as151/host_0').")
        if "destination_node" in missing_inputs:
            warnings.append("Mail reachability execution requires explicit destination node (e.g., 'as202/dns-auth-gmail').")
        if "suspected_domain" in missing_inputs:
            warnings.append("Abuse response execution requires explicit suspected_domain (e.g., 'gmail.com').")
        if {"prefix", "attacker_asn"} & set(missing_inputs):
            notes.append("Add both target prefix and attacker ASN for deterministic live execution.")
        if "fault_target" in missing_inputs:
            notes.append("Add explicit fault target to keep disturbance injection selector-scoped.")
        if {"source_node", "destination_node"} & set(missing_inputs):
            notes.append("Add both endpoint node IDs to keep service debugging bounded and replayable.")
        if "suspected_domain" in missing_inputs:
            notes.append("Add suspected_domain so the abuse workflow stays tied to a concrete investigation target.")

    return CompiledPlanResponse(
        request_id=request_id,
        status=status,
        warnings=warnings,
        errors=[],
        planner_mode="template_fallback",
        playbook_yaml=playbook_yaml,
        workspace=workspace,
        policy={"policy_profile": policy_profile},
        fallback_used=True,
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=notes,
    )
