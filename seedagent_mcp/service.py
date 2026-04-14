from __future__ import annotations

import ipaddress
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable, cast

import yaml

from mcp_client.seedops_api import SeedOpsAPI, SeedOpsError
from task_engine.orchestrator import TaskOrchestrator

from .models import (
    ArtifactsDownloadResponse,
    CompiledPlanResponse,
    OpsRunResponse,
    PolicyCheckResponse,
    VisibilityMode,
    WorkspaceAttachHint,
    WorkspacePlan,
)
from .planner_fallback import compile_fallback_plan
from .planner_llm import compile_llm_plan
from .policy import check_playbook_policy, evaluate_command_policy, resolve_policy_profile


_TERMINAL_JOB_STATUSES = {"succeeded", "succeeded_with_errors", "failed", "canceled", "interrupted"}
_RISKY_PLAYBOOK_ACTIONS = {"inject_fault", "bgp_announce_prefix", "bgp_withdraw_prefix", "ops_exec", "pcap_capture"}
_RISKY_REQUEST_HINTS = (
    "inject_fault",
    "fault",
    "kill process",
    "pkill",
    "route add",
    "route del",
    "ip link down",
    "disconnect interface",
    "断网",
    "注入故障",
)

_PREFIX_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}/\d{1,2}\b")
_ATTACKER_ASN_RE = re.compile(r"\b(?:as|asn)\s*([0-9]{1,6})\b", re.IGNORECASE)
_SELECTOR_ALIAS_MAP = {
    "asns": "asn",
    "roles": "role",
    "node_ids": "node_id",
    "node_names": "node_name",
    "classes": "class",
    "networks": "network",
    "container_names": "container_name",
}
_SELECTOR_FIELD_CANDIDATES = {
    "asn": ("asn", "asns"),
    "role": ("role", "roles"),
    "node_id": ("node_id", "node_ids", "node"),
    "node_name": ("node_name", "node_names"),
    "class": ("class", "classes"),
    "network": ("network", "networks"),
    "container_name": ("container_name", "container_names"),
}
_SELECTOR_ACTIONS = {
    "inventory_list_nodes",
    "ops_exec",
    "ops_logs",
    "routing_bgp_summary",
    "routing_protocol_summary",
    "routing_looking_glass",
    "ping",
    "traceroute",
    "inject_fault",
    "bgp_announce_prefix",
    "bgp_withdraw_prefix",
    "capture_evidence",
    "pcap_capture",
}
_SAFE_SELECTOR_DEFAULT_ACTIONS = {
    "ops_logs",
    "routing_protocol_summary",
    "routing_looking_glass",
    "routing_bgp_summary",
    "ping",
    "traceroute",
    "pcap_capture",
}
_SUPPORTED_SELECTOR_KEYS = {
    "asn",
    "role",
    "node_id",
    "node_name",
    "class",
    "network",
    "container_name",
    "labels",
}
_DEFAULT_SAVE_AS_ACTIONS = {
    "workspace_refresh",
    "inventory_list_nodes",
    "ops_exec",
    "ops_logs",
    "routing_protocol_summary",
    "routing_looking_glass",
    "routing_bgp_summary",
    "ping",
    "traceroute",
    "inject_fault",
    "bgp_announce_prefix",
    "bgp_withdraw_prefix",
    "capture_evidence",
    "pcap_capture",
}
_VALID_EVIDENCE_TYPES = {"routing_snapshot", "network_state", "process_list", "logs", "full"}


def _normalize_prefix(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return str(ipaddress.ip_network(text, strict=False))
    except Exception:
        return None


def _extract_prefix_from_request(request: str) -> str | None:
    match = _PREFIX_RE.search(str(request or ""))
    if not match:
        return None
    return _normalize_prefix(match.group(0))


def _extract_attacker_asn_from_request(request: str) -> int | None:
    match = _ATTACKER_ASN_RE.search(str(request or ""))
    if not match:
        return None
    try:
        return int(match.group(1))
    except Exception:
        return None


def _default_hijack_protocol_id(prefix: str) -> str:
    return f"seedops_hijack_{prefix.replace('/', '_').replace('.', '_')}"


def _prefix_probe_ip(prefix: str) -> str:
    try:
        net = ipaddress.ip_network(prefix, strict=False)
        for host in net.hosts():
            return str(host)
    except Exception:
        pass
    return "1.1.1.1"


def _canonicalize_selector(selector: Any, *, owner: str, warnings: list[str]) -> tuple[Any, bool]:
    if not isinstance(selector, dict):
        return selector, False

    changed = False
    for alias, canonical in _SELECTOR_ALIAS_MAP.items():
        if alias not in selector:
            continue
        alias_value = selector.pop(alias)
        if canonical not in selector:
            selector[canonical] = alias_value
            warnings.append(f"{owner} selector key '{alias}' normalized to '{canonical}'.")
        else:
            warnings.append(f"{owner} selector key '{alias}' ignored because '{canonical}' already exists.")
        changed = True
    return selector, changed


def _selector_candidates_present(*mappings: Any) -> bool:
    for mapping in mappings:
        if not isinstance(mapping, dict):
            continue
        for keys in _SELECTOR_FIELD_CANDIDATES.values():
            for key in keys:
                value = mapping.get(key)
                if value is None:
                    continue
                if isinstance(value, str) and not value.strip():
                    continue
                if isinstance(value, (list, dict)) and not value:
                    continue
                return True
    return False


def _ensure_selector_mapping(step: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    selector = step.get("selector")
    if selector is None:
        step["selector"] = {}
        return step["selector"], True
    if isinstance(selector, dict):
        return selector, False
    return None, False


def _coalesce_value(*values: Any) -> Any:
    for value in values:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and not value:
            continue
        return value
    return None


def _extract_template_var_name(value: Any) -> str | None:
    text = str(value or "").strip()
    if not (text.startswith("{{") and text.endswith("}}")):
        return None
    expr = text[2:-2].strip()
    if expr.startswith("vars."):
        expr = expr[5:].strip()
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", expr):
        return expr
    return None


def _inline_vars(value: Any, *, vars_map: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {key: _inline_vars(item, vars_map=vars_map) for key, item in value.items()}
    if isinstance(value, list):
        return [_inline_vars(item, vars_map=vars_map) for item in value]
    var_name = _extract_template_var_name(value)
    if var_name and var_name in vars_map:
        return vars_map[var_name]
    return value


def _known_asns_from_runtime(runtime_context: dict[str, Any] | None) -> set[int]:
    if not isinstance(runtime_context, dict):
        return set()
    inventory_summary = runtime_context.get("inventory_summary")
    if not isinstance(inventory_summary, dict):
        return set()
    values = inventory_summary.get("asns") or []
    known: set[int] = set()
    if isinstance(values, list):
        for item in values:
            try:
                known.add(int(item))
            except Exception:
                continue
    return known


def _example_id_asns_from_request(request: str) -> set[int]:
    found: set[int] = set()
    for match in re.finditer(r"\b[A-Z](\d{2})\b", str(request or ""), flags=re.IGNORECASE):
        try:
            found.add(int(match.group(1)))
        except Exception:
            continue
    return found


def _normalize_selector_example_id_asns(
    selector: dict[str, Any],
    *,
    request: str,
    known_asns: set[int],
    owner: str,
    warnings: list[str],
) -> bool:
    if not known_asns or "asn" not in selector:
        return False

    example_id_asns = _example_id_asns_from_request(request)
    if not example_id_asns:
        return False

    raw_value = selector.get("asn")
    values = raw_value if isinstance(raw_value, list) else [raw_value]
    normalized: list[Any] = []
    changed = False
    for item in values:
        try:
            asn = int(item)
        except Exception:
            normalized.append(item)
            continue

        if asn in example_id_asns and asn not in known_asns:
            changed = True
            continue

        if asn in known_asns or asn not in example_id_asns:
            normalized.append(asn)

    if not normalized:
        selector.pop("asn", None)
        warnings.append(f"{owner} dropped selector.asn values that were inferred from example IDs instead of runtime ASNs.")
        return True

    if raw_value != normalized:
        selector["asn"] = normalized
        warnings.append(f"{owner} removed selector.asn values that matched example IDs but not runtime ASNs.")
        changed = True
    return changed


def _command_from_candidate(value: Any) -> tuple[str | None, bool]:
    if isinstance(value, list):
        commands = [str(item).strip() for item in value if str(item).strip()]
        if not commands:
            return None, False
        return " ; ".join(commands), len(commands) > 1

    text = str(value or "").strip()
    if not text:
        return None, False
    return text, False


def _default_save_as_name(step: dict[str, Any], *, action: str, index: int) -> str:
    candidate = str(step.get("id") or step.get("name") or "").strip()
    if candidate:
        return candidate
    return f"{action}_{index}"


def _is_frr_live_drill_request(request: str) -> bool:
    text = str(request or "").strip().lower()
    if "frr" not in text:
        return False
    if not any(token in text for token in ("route injection", "inject", "announce", "withdraw", "rollback")):
        return False
    return any(token in text for token in ("live", "drill", "rollback", "withdraw"))


def _normalize_frr_live_drill(
    parsed: dict[str, Any],
    *,
    defaults: dict[str, Any] | None,
    steps: list[Any],
    fallback_prefix: str | None,
    warnings: list[str],
) -> bool:
    if not _is_frr_live_drill_request(parsed.get("_request_hint") or ""):
        return False

    desired_selector = {"asn": [151], "role": ["BorderRouter"]}
    prefix = fallback_prefix or "198.51.100.0/24"
    changed = False

    if not isinstance(defaults, dict):
        defaults = {}
        parsed["defaults"] = defaults
        changed = True
    if defaults.get("selector") != desired_selector:
        defaults["selector"] = dict(desired_selector)
        warnings.append("LLM playbook normalized FRR live-drill selector to asn=[151], role=[BorderRouter].")
        changed = True

    announce_index: int | None = None
    withdraw_index: int | None = None
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        action = str(step.get("action") or "").strip()
        step_id = str(step.get("id") or step.get("name") or "").strip().lower()
        if action not in {"bgp_announce_prefix", "bgp_withdraw_prefix"}:
            if action == "ops_exec":
                command_text = str(step.get("command") or "").strip().lower()
                if (
                    "vtysh" in command_text
                    or "show ip bgp" in command_text
                    or "show bgp ipv4 unicast" in command_text
                    or step_id.startswith("verify_prefix_")
                ):
                    if step.get("selector") != desired_selector:
                        step["selector"] = dict(desired_selector)
                        warnings.append(
                            f"LLM playbook step {step_id or action} narrowed FRR verification shell scope to the customer FRR router."
                        )
                        changed = True
                continue
            if action == "routing_bgp_summary":
                selector = step.get("selector")
                selector_asn = None
                if isinstance(selector, dict):
                    selector_asn = selector.get("asn")
                is_customer_scope = (
                    selector_asn == [151]
                    or selector_asn == 151
                    or "customer_router" in step_id
                    or "customer_summary" in step_id
                    or step_id.endswith("customer")
                )
                if is_customer_scope:
                    step["action"] = "routing_protocol_summary"
                    step["backend"] = "auto"
                    step["selector"] = dict(desired_selector)
                    warnings.append(
                        f"LLM playbook step {step_id or action} converted routing_bgp_summary to backend-aware routing_protocol_summary for FRR verification."
                    )
                    changed = True
                continue
            continue
        if step.get("selector") != desired_selector:
            step["selector"] = dict(desired_selector)
            warnings.append(
                f"LLM playbook step[{index + 1}] {action} normalized to FRR live-drill selector scope."
            )
            changed = True
        if not str(step.get("prefix") or "").strip():
            step["prefix"] = prefix
            warnings.append(f"LLM playbook step[{index + 1}] {action} defaulted FRR live-drill prefix to {prefix}.")
            changed = True
        if not str(step.get("protocol_id") or "").strip():
            step["protocol_id"] = "a12_frr_inject"
            warnings.append(
                f"LLM playbook step[{index + 1}] {action} defaulted FRR live-drill protocol_id to a12_frr_inject."
            )
            changed = True
        if not str(step.get("table") or "").strip():
            step["table"] = "t_direct"
            warnings.append(f"LLM playbook step[{index + 1}] {action} defaulted FRR live-drill table to t_direct.")
            changed = True
        if action == "bgp_announce_prefix" and announce_index is None:
            announce_index = index
        if action == "bgp_withdraw_prefix" and withdraw_index is None:
            withdraw_index = index
            if not str(step.get("on_error") or "").strip():
                step["on_error"] = "continue"
                warnings.append(
                    f"LLM playbook step[{index + 1}] {action} defaulted on_error=continue for FRR rollback safety."
                )
                changed = True

    if announce_index is None:
        return changed

    if withdraw_index is None:
        steps.append(
            {
                "action": "bgp_withdraw_prefix",
                "id": "rollback",
                "selector": dict(desired_selector),
                "prefix": prefix,
                "protocol_id": "a12_frr_inject",
                "table": "t_direct",
                "save_as": "rollback",
                "on_error": "continue",
            }
        )
        withdraw_index = len(steps) - 1
        warnings.append("LLM playbook appended explicit FRR withdraw rollback step for the live drill.")
        changed = True

    def _has_verification(start: int, end: int | None) -> bool:
        upper = len(steps) if end is None else end
        for row in steps[start:upper]:
            if not isinstance(row, dict):
                continue
            if str(row.get("action") or "").strip() in {"routing_looking_glass", "routing_protocol_summary"}:
                return True
        return False

    if not _has_verification(0, announce_index):
        steps.insert(
            announce_index,
            {
                "action": "routing_looking_glass",
                "id": "pre_frr_state",
                "selector": dict(desired_selector),
                "prefix": prefix,
                "backend": "frr",
                "save_as": "pre_frr_state",
            },
        )
        announce_index += 1
        withdraw_index += 1
        warnings.append("LLM playbook inserted pre-announce FRR route-state verification.")
        changed = True

    if not _has_verification(announce_index + 1, withdraw_index):
        steps.insert(
            announce_index + 1,
            {
                "action": "routing_looking_glass",
                "id": "post_announce_frr_state",
                "selector": dict(desired_selector),
                "prefix": prefix,
                "backend": "frr",
                "save_as": "post_announce_frr_state",
            },
        )
        withdraw_index += 1
        warnings.append("LLM playbook inserted post-announce FRR route-state verification.")
        changed = True

    if not _has_verification(withdraw_index + 1, None):
        steps.insert(
            withdraw_index + 1,
            {
                "action": "routing_looking_glass",
                "id": "post_withdraw_frr_state",
                "selector": dict(desired_selector),
                "prefix": prefix,
                "backend": "frr",
                "save_as": "post_withdraw_frr_state",
                "on_error": "continue",
            },
        )
        warnings.append("LLM playbook inserted post-withdraw FRR verification.")
        changed = True

    return changed


def _promote_selector_fields(
    step: dict[str, Any],
    *,
    action: str,
    index: int,
    warnings: list[str],
    legacy_params: dict[str, Any] | None = None,
) -> bool:
    if action not in _SELECTOR_ACTIONS:
        return False

    changed = False
    existing_selector = step.get("selector")
    canonicalized_selector, selector_changed = _canonicalize_selector(
        existing_selector,
        owner=f"LLM playbook step[{index}]",
        warnings=warnings,
    )
    if selector_changed:
        step["selector"] = canonicalized_selector
        changed = True

    if isinstance(legacy_params, dict):
        nested_selector = legacy_params.pop("selector", None)
        if isinstance(nested_selector, dict):
            selector, created = _ensure_selector_mapping(step)
            if selector is not None:
                if created:
                    warnings.append(f"LLM playbook step[{index}] {action} created selector from params.selector.")
                    changed = True
                canonicalized_nested, nested_changed = _canonicalize_selector(
                    nested_selector,
                    owner=f"LLM playbook step[{index}] params.selector",
                    warnings=warnings,
                )
                if nested_changed:
                    changed = True
                for key, value in canonicalized_nested.items():
                    if _coalesce_value(selector.get(key)) is None:
                        selector[key] = value
                        changed = True
                warnings.append(f"LLM playbook step[{index}] {action} promoted params.selector to selector.")
        canonicalized_params, params_changed = _canonicalize_selector(
            legacy_params,
            owner=f"LLM playbook step[{index}] params",
            warnings=warnings,
        )
        if params_changed:
            step["params"] = canonicalized_params
            changed = True

    if not _selector_candidates_present(step, legacy_params):
        return changed

    selector, created = _ensure_selector_mapping(step)
    if selector is None:
        return changed
    if created:
        warnings.append(f"LLM playbook step[{index}] {action} created selector from legacy fields.")
        changed = True

    for canonical, keys in _SELECTOR_FIELD_CANDIDATES.items():
        if _coalesce_value(selector.get(canonical)) is not None:
            for key in keys:
                if key != canonical:
                    if key in step:
                        step.pop(key, None)
                        changed = True
                    if isinstance(legacy_params, dict) and key in legacy_params:
                        legacy_params.pop(key, None)
                        changed = True
            continue

        promoted = None
        source = ""
        consumed_key = ""
        for key in keys:
            if key in step and _coalesce_value(step.get(key)) is not None:
                promoted = step.pop(key)
                source = "step"
                consumed_key = key
                changed = True
                break
            if isinstance(legacy_params, dict) and key in legacy_params and _coalesce_value(legacy_params.get(key)) is not None:
                promoted = legacy_params.pop(key)
                source = "params"
                consumed_key = key
                changed = True
                break

        if promoted is not None:
            selector[canonical] = promoted
            warnings.append(
                f"LLM playbook step[{index}] {action} promoted {source}.{consumed_key} to selector.{canonical}."
            )

    return changed


def _normalize_selector_scope_aliases(
    step: dict[str, Any],
    *,
    action: str,
    index: int,
    warnings: list[str],
) -> bool:
    changed = False

    target = step.get("target")
    if step.get("selector") is None and isinstance(target, dict):
        scope = str(target.get("scope") or "").strip().lower()
        if scope in {"all", "all_nodes", "all-nodes"}:
            step["selector"] = {}
            step.pop("target", None)
            warnings.append(
                f"LLM playbook step[{index}] {action} promoted target.scope={scope!r} to selector={{}}."
            )
            changed = True

    selector = step.get("selector")
    if isinstance(selector, str):
        scope = selector.strip().lower()
        if scope in {"all", "*", "all_nodes", "all-nodes"}:
            step["selector"] = {}
            warnings.append(
                f"LLM playbook step[{index}] {action} normalized selector={scope!r} to selector={{}}."
            )
            changed = True
            return changed
        return changed
    if not isinstance(selector, dict):
        return changed

    all_value = selector.get("all")
    if bool(all_value):
        selector.pop("all", None)
        warnings.append(
            f"LLM playbook step[{index}] {action} normalized selector.all=true to selector={{}}."
        )
        changed = True

    scope = str(selector.get("scope") or "").strip().lower()
    if scope in {"all", "all_nodes", "all-nodes"}:
        selector.pop("scope", None)
        warnings.append(
            f"LLM playbook step[{index}] {action} normalized selector.scope={scope!r} to selector={{}}."
        )
        changed = True

    if "from_inventory" in selector:
        selector.pop("from_inventory", None)
        warnings.append(
            f"LLM playbook step[{index}] {action} normalized unsupported selector.from_inventory to selector={{}}."
        )
        changed = True

    unknown_keys = sorted(str(key) for key in selector.keys() if str(key) not in _SUPPORTED_SELECTOR_KEYS)
    for key in unknown_keys:
        selector.pop(key, None)
        warnings.append(
            f"LLM playbook step[{index}] {action} dropped unsupported selector key {key!r}."
        )
        changed = True

    return changed


def _best_effort_selector_for_step(
    *,
    defaults: dict[str, Any] | None,
    steps: list[Any],
    current_index: int,
) -> dict[str, Any]:
    if isinstance(defaults, dict) and isinstance(defaults.get("selector"), dict):
        return dict(defaults["selector"])

    for previous in reversed(steps[: current_index - 1]):
        if not isinstance(previous, dict):
            continue
        selector = previous.get("selector")
        if isinstance(selector, dict):
            return dict(selector)

    return {}


def _normalize_llm_playbook_yaml(
    playbook_yaml: str,
    *,
    request: str = "",
    runtime_context: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    """Patch common LLM omissions to keep valid plans on the primary path."""

    source = str(playbook_yaml or "")
    if not source.strip():
        return source, []

    try:
        parsed = yaml.safe_load(source) or {}
    except Exception:
        return source, []

    if not isinstance(parsed, dict):
        return source, []
    changed = False
    warnings: list[str] = []
    vars_map = parsed.get("vars") if isinstance(parsed.get("vars"), dict) else {}
    known_asns = _known_asns_from_runtime(runtime_context)
    parsed["_request_hint"] = request
    if "playbook_version" in parsed and "version" not in parsed:
        parsed["version"] = parsed.pop("playbook_version")
        changed = True
        warnings.append("LLM playbook normalized playbook_version to version.")
    if vars_map:
        if isinstance(parsed.get("defaults"), dict):
            parsed["defaults"] = _inline_vars(parsed["defaults"], vars_map=vars_map)
        if isinstance(parsed.get("steps"), list):
            parsed["steps"] = _inline_vars(parsed["steps"], vars_map=vars_map)
        parsed.pop("vars", None)
        changed = True
        warnings.append("LLM playbook inlined vars references into defaults and steps.")
    defaults = parsed.get("defaults")
    if isinstance(defaults, dict) and isinstance(defaults.get("selector"), dict):
        canonicalized_defaults, defaults_changed = _canonicalize_selector(
            defaults.get("selector"),
            owner="LLM playbook defaults",
            warnings=warnings,
        )
        if defaults_changed:
            defaults["selector"] = canonicalized_defaults
            changed = True
        if _normalize_selector_example_id_asns(
            defaults["selector"],
            request=request,
            known_asns=known_asns,
            owner="LLM playbook defaults",
            warnings=warnings,
        ):
            changed = True
    steps = parsed.get("steps")
    if not isinstance(steps, list):
        return source, []
    finally_steps = parsed.pop("finally", None)
    if isinstance(finally_steps, list) and finally_steps:
        for entry in finally_steps:
            if isinstance(entry, dict) and not str(entry.get("on_error") or "").strip():
                entry["on_error"] = "continue"
        steps.extend(finally_steps)
        changed = True
        warnings.append("LLM playbook normalized finally block into ordered rollback steps.")

    discovered_prefix: str | None = None
    for step in steps:
        if not isinstance(step, dict):
            continue
        prefix = _normalize_prefix(step.get("prefix"))
        if prefix:
            discovered_prefix = prefix
            break
    fallback_prefix = discovered_prefix or _extract_prefix_from_request(request)

    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            continue
        action = str(step.get("action") or "").strip()
        legacy_params = step.get("params") if isinstance(step.get("params"), dict) else None
        legacy_with = step.pop("with", None) if isinstance(step.get("with"), dict) else None
        if isinstance(legacy_with, dict):
            for field, value in legacy_with.items():
                if step.get(field) is None:
                    step[field] = value
                    changed = True
                    warnings.append(
                        f"LLM playbook step[{index}] {action} promoted legacy with.{field} field."
                    )

        if _promote_selector_fields(
            step,
            action=action,
            index=index,
            warnings=warnings,
            legacy_params=legacy_params,
        ):
            changed = True
        if _normalize_selector_scope_aliases(
            step,
            action=action,
            index=index,
            warnings=warnings,
        ):
            changed = True
        selector = step.get("selector")
        if isinstance(selector, dict) and _normalize_selector_example_id_asns(
            selector,
            request=request,
            known_asns=known_asns,
            owner=f"LLM playbook step[{index}] {action}",
            warnings=warnings,
        ):
            changed = True
        if action in _SAFE_SELECTOR_DEFAULT_ACTIONS and step.get("selector") is None:
            inherited_selector = _best_effort_selector_for_step(
                defaults=defaults if isinstance(defaults, dict) else None,
                steps=steps,
                current_index=index,
            )
            step["selector"] = inherited_selector
            changed = True
            if inherited_selector:
                warnings.append(
                    f"LLM playbook step[{index}] {action} inherited selector from prior scope."
                )
            else:
                warnings.append(
                    f"LLM playbook step[{index}] {action} missing selector; defaulted to selector={{}}."
                )

        if action == "ops_exec":
            command = str(step.get("command") or "").strip()
            if not command:
                candidate = _coalesce_value(
                    step.pop("commands", None),
                    legacy_params.pop("command", None) if isinstance(legacy_params, dict) else None,
                    legacy_params.pop("commands", None) if isinstance(legacy_params, dict) else None,
                    step.pop("cmd", None),
                    legacy_params.pop("cmd", None) if isinstance(legacy_params, dict) else None,
                )
                normalized_command, merged = _command_from_candidate(candidate)
                if normalized_command:
                    step["command"] = normalized_command
                    changed = True
                    if merged:
                        warnings.append(
                            f"LLM playbook step[{index}] ops_exec merged legacy commands into a single command string."
                        )
                    else:
                        warnings.append(
                            f"LLM playbook step[{index}] ops_exec promoted legacy command field to 'command'."
                        )
            if isinstance(legacy_params, dict):
                for field in ("timeout_seconds", "parallelism", "max_output_chars"):
                    if step.get(field) is None:
                        field_value = _coalesce_value(legacy_params.pop(field, None))
                        if field_value is not None:
                            step[field] = field_value
                            changed = True
                            warnings.append(
                                f"LLM playbook step[{index}] ops_exec promoted legacy {field} field."
                            )

        if action in {"ops_logs", "routing_bgp_summary"} and isinstance(legacy_params, dict):
            if action == "ops_logs" and step.get("tail") is None:
                tail_value = _coalesce_value(
                    step.get("tail"),
                    legacy_params.pop("tail_lines", None),
                    legacy_params.pop("tail", None),
                    legacy_params.pop("lines", None),
                )
                if tail_value is not None:
                    step["tail"] = tail_value
                    changed = True
                    warnings.append(f"LLM playbook step[{index}] ops_logs promoted legacy tail field to 'tail'.")

        if action == "capture_evidence":
            if step.get("selector") is None:
                inherited_selector = _best_effort_selector_for_step(
                    defaults=defaults if isinstance(defaults, dict) else None,
                    steps=steps,
                    current_index=index,
                )
                step["selector"] = inherited_selector
                changed = True
                if inherited_selector:
                    warnings.append(
                        f"LLM playbook step[{index}] capture_evidence inherited selector from prior scope."
                    )
                else:
                    warnings.append(
                        f"LLM playbook step[{index}] capture_evidence missing selector; defaulted to selector={{}}."
                    )
            evidence_type = step.get("evidence_type")
            if evidence_type is None or (isinstance(evidence_type, str) and not evidence_type.strip()):
                legacy_evidence_type = _coalesce_value(
                    legacy_params.pop("evidence_type", None) if isinstance(legacy_params, dict) else None
                )
                if legacy_evidence_type is not None:
                    step["evidence_type"] = legacy_evidence_type
                    changed = True
                    warnings.append(
                        f"LLM playbook step[{index}] capture_evidence promoted legacy evidence_type field."
                    )
                else:
                    step["evidence_type"] = "full"
                    changed = True
                    warnings.append(
                        f"LLM playbook step[{index}] capture_evidence missing evidence_type; defaulted to 'full'."
                    )
            evidence_type_text = str(step.get("evidence_type") or "").strip()
            if evidence_type_text and evidence_type_text not in _VALID_EVIDENCE_TYPES:
                step["evidence_type"] = "full"
                changed = True
                warnings.append(
                    f"LLM playbook step[{index}] capture_evidence normalized unsupported evidence_type to 'full'."
                )
        if action in {"ping", "traceroute"}:
            if isinstance(legacy_params, dict):
                source_node = _coalesce_value(
                    step.pop("source", None),
                    legacy_params.pop("source", None),
                    legacy_params.pop("src", None),
                )
                selector = step.get("selector")
                if source_node is not None:
                    if not isinstance(selector, dict):
                        selector, created = _ensure_selector_mapping(step)
                        if created:
                            changed = True
                    if isinstance(selector, dict) and _coalesce_value(selector.get("node_id")) is None:
                        selector["node_id"] = source_node
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] {action} promoted legacy source to selector.node_id."
                        )

                if step.get("count") is None:
                    count_value = _coalesce_value(legacy_params.pop("count", None))
                    if count_value is not None:
                        step["count"] = count_value
                        changed = True
                        warnings.append(f"LLM playbook step[{index}] {action} promoted legacy count field.")

                if step.get("timeout_seconds") is None:
                    timeout_value = _coalesce_value(
                        legacy_params.pop("timeout_seconds", None),
                        legacy_params.pop("timeout", None),
                    )
                    if timeout_value is not None:
                        step["timeout_seconds"] = timeout_value
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] {action} promoted legacy timeout field to timeout_seconds."
                        )

                if step.get("parallelism") is None:
                    parallelism_value = _coalesce_value(legacy_params.pop("parallelism", None))
                    if parallelism_value is not None:
                        step["parallelism"] = parallelism_value
                        changed = True
                        warnings.append(f"LLM playbook step[{index}] {action} promoted legacy parallelism field.")

                if step.get("max_output_chars") is None:
                    output_value = _coalesce_value(legacy_params.pop("max_output_chars", None))
                    if output_value is not None:
                        step["max_output_chars"] = output_value
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] {action} promoted legacy max_output_chars field."
                        )

            dst = step.get("dst")
            if dst is None or (isinstance(dst, str) and not dst.strip()):
                legacy_dst = _coalesce_value(
                    step.pop("target", None),
                    step.pop("destination", None),
                    legacy_params.pop("dst", None) if isinstance(legacy_params, dict) else None,
                    legacy_params.pop("target", None) if isinstance(legacy_params, dict) else None,
                    legacy_params.pop("destination", None) if isinstance(legacy_params, dict) else None,
                    (
                        legacy_params.pop("targets", None)[0]
                        if isinstance(legacy_params, dict)
                        and isinstance(legacy_params.get("targets"), list)
                        and legacy_params.get("targets")
                        else None
                    ),
                )
                if legacy_dst is not None:
                    step["dst"] = legacy_dst
                    changed = True
                    warnings.append(f"LLM playbook step[{index}] {action} promoted legacy target field to 'dst'.")
                else:
                    step["dst"] = _prefix_probe_ip(fallback_prefix) if fallback_prefix else "1.1.1.1"
                    changed = True
                    if fallback_prefix:
                        warnings.append(
                            f"LLM playbook step[{index}] {action} missing dst; defaulted from request prefix probe IP."
                        )
                    else:
                        warnings.append(f"LLM playbook step[{index}] {action} missing dst; defaulted to 1.1.1.1.")

            dst_text = str(step.get("dst") or "").strip()
            if dst_text and "probe_ip" in dst_text and fallback_prefix:
                step["dst"] = _prefix_probe_ip(fallback_prefix)
                changed = True
                warnings.append(
                    f"LLM playbook step[{index}] {action} normalized probe_ip template to request prefix probe IP."
                )
        if action == "sleep":
            seconds = step.get("seconds")
            if seconds is None or (isinstance(seconds, str) and not seconds.strip()):
                legacy_seconds = _coalesce_value(legacy_params.pop("seconds", None) if isinstance(legacy_params, dict) else None)
                if legacy_seconds is not None:
                    step["seconds"] = legacy_seconds
                    changed = True
                    warnings.append(f"LLM playbook step[{index}] sleep promoted legacy seconds field.")
                else:
                    step["seconds"] = 1
                    changed = True
                    warnings.append(f"LLM playbook step[{index}] sleep missing seconds; defaulted to 1.")
        if action == "inject_fault":
            if isinstance(legacy_params, dict):
                if step.get("fault_type") is None or (isinstance(step.get("fault_type"), str) and not str(step.get("fault_type")).strip()):
                    fault_type = _coalesce_value(
                        step.pop("fault", None),
                        legacy_params.pop("fault", None),
                        legacy_params.pop("fault_type", None),
                        step.pop("type", None),
                    )
                    if fault_type is not None:
                        step["fault_type"] = fault_type
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] inject_fault promoted legacy fault field to 'fault_type'."
                        )

                if step.get("interface") is None or (isinstance(step.get("interface"), str) and not str(step.get("interface")).strip()):
                    interface = _coalesce_value(
                        step.pop("interface", None),
                        legacy_params.pop("interface", None),
                        legacy_params.pop("iface", None),
                    )
                    if interface is not None:
                        step["interface"] = interface
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] inject_fault promoted legacy interface field."
                        )

                if step.get("timeout_seconds") is None:
                    timeout_value = _coalesce_value(
                        legacy_params.pop("timeout_seconds", None),
                        legacy_params.pop("duration_seconds", None),
                    )
                    if timeout_value is not None:
                        step["timeout_seconds"] = timeout_value
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] inject_fault promoted legacy timeout field to timeout_seconds."
                        )

                if not isinstance(step.get("params"), str):
                    fault_type_text = str(step.get("fault_type") or "").strip().lower()
                    param_value = None
                    if fault_type_text == "packet_loss":
                        param_value = _coalesce_value(
                            legacy_params.pop("percent", None),
                            legacy_params.pop("loss", None),
                        )
                    elif fault_type_text == "latency":
                        param_value = _coalesce_value(
                            legacy_params.pop("ms", None),
                            legacy_params.pop("milliseconds", None),
                            legacy_params.pop("delay", None),
                        )
                    elif fault_type_text == "bandwidth":
                        param_value = _coalesce_value(
                            legacy_params.pop("rate", None),
                            legacy_params.pop("bandwidth", None),
                        )
                    elif fault_type_text == "kill_process":
                        param_value = _coalesce_value(legacy_params.pop("process", None))
                    elif fault_type_text == "disconnect":
                        param_value = _coalesce_value(
                            legacy_params.pop("interface", None),
                            legacy_params.pop("iface", None),
                        )

                    if param_value is not None:
                        step["params"] = str(param_value)
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] inject_fault normalized legacy params for '{fault_type_text}'."
                        )
                    else:
                        step.pop("params", None)
                        changed = True
        if action == "pcap_capture" and isinstance(legacy_params, dict):
            for field in ("interface", "duration_seconds", "filter", "max_bytes", "parallelism"):
                if step.get(field) is None:
                    field_value = _coalesce_value(legacy_params.pop(field, None))
                    if field_value is not None:
                        step[field] = field_value
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] pcap_capture promoted legacy {field} field."
                        )
        if action == "capture_evidence" and isinstance(legacy_params, dict):
            for field in ("evidence_type", "timeout_seconds", "parallelism", "max_output_chars"):
                if step.get(field) is None:
                    field_value = _coalesce_value(legacy_params.pop(field, None))
                    if field_value is not None:
                        step[field] = field_value
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] capture_evidence promoted legacy {field} field."
                        )
        if isinstance(step.get("params"), dict) and not step["params"]:
            step.pop("params", None)
            changed = True
        if action in {"bgp_announce_prefix", "bgp_withdraw_prefix"}:
            if isinstance(legacy_params, dict):
                for field in ("prefix", "protocol_id", "table", "timeout_seconds", "parallelism", "max_output_chars"):
                    if step.get(field) is None:
                        field_value = _coalesce_value(legacy_params.pop(field, None))
                        if field_value is not None:
                            step[field] = field_value
                            changed = True
                            warnings.append(
                                f"LLM playbook step[{index}] {action} promoted legacy {field} field."
                            )
            if step.get("selector") is None:
                inherited_selector = _best_effort_selector_for_step(
                    defaults=defaults if isinstance(defaults, dict) else None,
                    steps=steps,
                    current_index=index,
                )
                if inherited_selector:
                    step["selector"] = inherited_selector
                    changed = True
                    warnings.append(
                        f"LLM playbook step[{index}] {action} inherited selector from prior scope."
                    )
                else:
                    attacker_asn = _extract_attacker_asn_from_request(request)
                    if attacker_asn is not None:
                        step["selector"] = {"asn": [attacker_asn]}
                        changed = True
                        warnings.append(
                            f"LLM playbook step[{index}] {action} missing selector; defaulted selector.asn from request attacker ASN."
                        )

            original_prefix = step.get("prefix")
            normalized_prefix = _normalize_prefix(original_prefix)
            if not normalized_prefix and fallback_prefix:
                normalized_prefix = fallback_prefix
                step["prefix"] = fallback_prefix
                changed = True
                if str(original_prefix or "").strip():
                    warnings.append(
                        f"LLM playbook step[{index}] {action} had invalid prefix; replaced with {fallback_prefix}."
                    )
                else:
                    warnings.append(
                        f"LLM playbook step[{index}] {action} missing prefix; defaulted to {fallback_prefix}."
                    )
            if normalized_prefix:
                protocol_id = str(step.get("protocol_id") or "").strip()
                if not protocol_id:
                    step["protocol_id"] = _default_hijack_protocol_id(normalized_prefix)
                    changed = True
                    warnings.append(
                        f"LLM playbook step[{index}] {action} missing protocol_id; defaulted from prefix."
                    )
                table = str(step.get("table") or "").strip()
                if not table:
                    step["table"] = "t_direct"
                    changed = True
                    warnings.append(f"LLM playbook step[{index}] {action} missing table; defaulted to t_direct.")
            if isinstance(step.get("params"), dict) and not step["params"]:
                step.pop("params", None)
                changed = True
        if action in _DEFAULT_SAVE_AS_ACTIONS:
            save_as = str(step.get("save_as") or "").strip()
            if not save_as:
                step["save_as"] = _default_save_as_name(step, action=action, index=index)
                changed = True
                warnings.append(
                    f"LLM playbook step[{index}] {action} missing save_as; defaulted from step identity."
                )

    if _normalize_frr_live_drill(
        parsed,
        defaults=defaults if isinstance(defaults, dict) else None,
        steps=steps,
        fallback_prefix=fallback_prefix,
        warnings=warnings,
    ):
        changed = True

    parsed.pop("_request_hint", None)

    if not changed:
        return source, []

    normalized = yaml.safe_dump(parsed, sort_keys=False, allow_unicode=False)
    return normalized, warnings


def _job_message(payload: dict[str, Any]) -> str:
    if not isinstance(payload, dict):
        return ""
    job = payload.get("job")
    if not isinstance(job, dict):
        return ""
    return str(job.get("message") or "")


def _is_server_restart_interrupt(status: str, payload: dict[str, Any]) -> bool:
    if str(status or "") != "interrupted":
        return False
    return "server restarted" in _job_message(payload).lower()


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


class SeedAgentService:
    """High-level orchestration service used by SeedAgent MCP tools."""

    _DEPRECATION_NOTICE = (
        "Legacy seedagent_* tool names are deprecated and will be removed in the next milestone. "
        "Use canonical seed_agent_* names instead."
    )

    def __init__(
        self,
        *,
        api_factory: Callable[[], SeedOpsAPI] | None = None,
        llm_planner: Callable[..., Any] = compile_llm_plan,
        fallback_planner: Callable[..., CompiledPlanResponse] = compile_fallback_plan,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self._api_factory = api_factory or SeedOpsAPI
        self._llm_planner = llm_planner
        self._fallback_planner = fallback_planner
        self._sleep = sleep_fn
        self._task_orchestrator: TaskOrchestrator | None = None

    def _response_meta(self, *, canonical_tool: str, invoked_tool: str | None = None) -> dict[str, Any]:
        invoked = str(invoked_tool or canonical_tool)
        alias_used = invoked != canonical_tool
        return {
            "canonical_tool": canonical_tool,
            "deprecated_alias_used": alias_used,
            "deprecations": [self._DEPRECATION_NOTICE] if alias_used else [],
        }

    @staticmethod
    def _scale_hint(total_nodes: int) -> str:
        if total_nodes <= 8:
            return "small"
        if total_nodes <= 32:
            return "medium"
        return "large"

    @classmethod
    def _summarize_inventory(cls, nodes: list[dict[str, Any]]) -> dict[str, Any]:
        roles: dict[str, int] = {}
        classes: dict[str, int] = {}
        asns: set[str] = set()
        for node in nodes:
            if not isinstance(node, dict):
                continue
            role = str(node.get("role") or "unknown")
            roles[role] = roles.get(role, 0) + 1
            asn = node.get("asn")
            if asn is not None and str(asn).strip():
                asns.add(str(asn))
            for klass in node.get("classes") or []:
                key = str(klass)
                classes[key] = classes.get(key, 0) + 1

        total_nodes = len(nodes)
        return {
            "total_nodes": total_nodes,
            "asn_count": len(asns),
            "asns": sorted(int(asn) for asn in asns if str(asn).isdigit()),
            "role_counts": roles,
            "class_counts": classes,
            "scale_hint": cls._scale_hint(total_nodes),
        }

    @staticmethod
    def _find_workspace_id(api: SeedOpsAPI, workspace_name: str) -> str | None:
        rows = api.workspace_list().get("workspaces", []) or []
        for row in rows:
            if isinstance(row, dict) and row.get("name") == workspace_name:
                workspace_id = str(row.get("workspace_id") or "").strip()
                if workspace_id:
                    return workspace_id
        return None

    @staticmethod
    def _attached_runtime_hint(workspace_payload: dict[str, Any]) -> dict[str, Any] | None:
        workspace = workspace_payload.get("workspace") if isinstance(workspace_payload.get("workspace"), dict) else {}
        attach_config = (
            workspace_payload.get("attach_config") if isinstance(workspace_payload.get("attach_config"), dict) else {}
        )
        attach_type = str(workspace.get("attach_type") or "").strip().lower()
        if attach_type == "compose" and attach_config.get("container_names"):
            attach = {"type": "compose"}
            output_dir = str(attach_config.get("output_dir") or "").strip()
            if output_dir:
                attach["output_dir"] = output_dir
            return attach
        if attach_type == "labels" and str(attach_config.get("name_regex") or "").strip():
            attach = {
                "type": "labels",
                "name_regex": str(attach_config.get("name_regex") or "").strip(),
            }
            label_prefix = str(attach_config.get("label_prefix") or "").strip()
            if label_prefix:
                attach["label_prefix"] = label_prefix
            return attach
        return None

    @staticmethod
    def _planner_context_from_inventory(
        *,
        workspace_id: str,
        inventory_summary: dict[str, Any] | None,
    ) -> dict[str, Any]:
        planner_context: dict[str, Any] = {"workspace_id": workspace_id}
        summary = inventory_summary if isinstance(inventory_summary, dict) else {}
        if summary:
            planner_context["inventory_summary"] = {
                "total_nodes": int(summary.get("total_nodes") or 0),
                "asn_count": int(summary.get("asn_count") or 0),
                "asns": list(summary.get("asns") or []),
                "role_counts": dict(summary.get("role_counts") or {}),
                "class_counts": dict(summary.get("class_counts") or {}),
                "scale_hint": str(summary.get("scale_hint") or "unknown"),
            }
        return planner_context

    def _ensure_workspace_context(
        self,
        api: SeedOpsAPI,
        *,
        workspace_name: str,
        attach_output_dir: str | None,
        attach_name_regex: str | None,
        visibility_mode: VisibilityMode = "runtime_full",
        create_if_missing: bool = True,
    ) -> tuple[str | None, dict[str, Any], dict[str, Any]]:
        workspace_id = self._find_workspace_id(api, workspace_name)
        if workspace_id is None and create_if_missing:
            workspace_id = self._ensure_workspace(api, workspace_name)
        if workspace_id is None:
            return None, {}, {}

        attach: dict[str, Any] | None = None
        if attach_output_dir:
            api.workspace_attach_compose(workspace_id, attach_output_dir)
            attach = {"type": "compose", "output_dir": attach_output_dir}
        elif attach_name_regex:
            api.workspace_attach_labels(workspace_id, attach_name_regex)
            attach = {"type": "labels", "name_regex": attach_name_regex}
        else:
            try:
                attach = self._attached_runtime_hint(api.workspace_get(workspace_id))
            except Exception:
                attach = None

        executor_context: dict[str, Any] = {
            "workspace_id": workspace_id,
            "visibility_mode": visibility_mode,
        }
        visibility_getter = getattr(api, "workspace_get_visibility", None)
        if callable(visibility_getter):
            try:
                executor_context["workspace_visibility"] = visibility_getter(workspace_id)
            except Exception:
                pass
        planner_context: dict[str, Any] = {"workspace_id": workspace_id}
        if attach is not None:
            refresh = api.workspace_refresh(workspace_id)
            listed = api.inventory_list_nodes(workspace_id, selector={})
            nodes = listed.get("nodes", []) if isinstance(listed, dict) else []
            if not isinstance(nodes, list):
                nodes = []
            inventory_summary = self._summarize_inventory(nodes)
            executor_context.update(
                {
                    "attach": attach,
                    "refresh_summary": refresh,
                    "inventory_nodes": nodes,
                    "inventory_summary": inventory_summary,
                }
            )
            planner_context = self._planner_context_from_inventory(
                workspace_id=workspace_id,
                inventory_summary=inventory_summary,
            )
        return workspace_id, executor_context, planner_context

    @staticmethod
    def _playbook_step_rows(playbook_yaml: str) -> list[dict[str, Any]]:
        try:
            parsed = yaml.safe_load(playbook_yaml or "") or {}
        except Exception:
            return []
        if not isinstance(parsed, dict):
            return []
        steps = parsed.get("steps") if isinstance(parsed.get("steps"), list) else []
        rows: list[dict[str, Any]] = []
        for index, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                continue
            action = str(step.get("action") or "").strip()
            if not action:
                continue
            rows.append(
                {
                    "id": str(step.get("id") or step.get("name") or f"step_{index}"),
                    "action": action,
                    "selector": dict(step.get("selector") or {}) if isinstance(step.get("selector"), dict) else {},
                    "command": str(step.get("command") or "").strip(),
                }
            )
        return rows

    @staticmethod
    def _tool_usage_summary(step_rows: list[dict[str, Any]]) -> dict[str, Any]:
        def _pack(rows: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "count": len(rows),
                "actions": sorted({str(row.get("action") or "") for row in rows if str(row.get("action") or "").strip()}),
                "step_ids": [str(row.get("id") or "") for row in rows if str(row.get("id") or "").strip()],
            }

        ops_exec_rows = [row for row in step_rows if row.get("action") == "ops_exec"]
        ops_logs_rows = [row for row in step_rows if row.get("action") == "ops_logs"]
        routing_rows = [row for row in step_rows if str(row.get("action") or "").startswith("routing_")]
        risky_rows = [row for row in step_rows if row.get("action") in _RISKY_PLAYBOOK_ACTIONS]
        high_level_rows = [row for row in step_rows if row.get("action") not in {"ops_exec", "ops_logs"}]
        return {
            "high_level": _pack(high_level_rows),
            "ops_exec": _pack(ops_exec_rows),
            "ops_logs": _pack(ops_logs_rows),
            "routing": _pack(routing_rows),
            "risky": _pack(risky_rows),
        }

    @staticmethod
    def _job_step_state_index(job_steps: dict[str, Any]) -> dict[str, dict[str, bool]]:
        rows = job_steps.get("steps", []) if isinstance(job_steps, dict) else []
        out: dict[str, dict[str, bool]] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            step_name = str(row.get("step_name") or "").strip()
            if not step_name:
                continue
            state = out.setdefault(step_name, {"finished": False, "failed": False})
            event_type = str(row.get("event_type") or "").strip()
            if event_type == "step.finished":
                state["finished"] = True
            elif event_type == "step.failed":
                state["failed"] = True
        return out

    @classmethod
    def _dashboard_reachability(
        cls,
        *,
        step_rows: list[dict[str, Any]],
        job_steps: dict[str, Any],
    ) -> dict[str, Any]:
        candidates: list[str] = []
        for row in step_rows:
            action = str(row.get("action") or "").strip()
            if action not in {"ops_exec", "ops_logs"}:
                continue
            haystack = " ".join(
                [
                    str(row.get("id") or ""),
                    action,
                    str(row.get("command") or ""),
                ]
            ).lower()
            if any(
                token in haystack
                for token in ("dashboard", "events.jsonl", "endpoint", "frontend", "proxy", "5000", "viewer", "probe")
            ):
                candidates.append(str(row.get("id") or ""))

        if not candidates:
            return {"status": "not_checked", "step_ids": [], "finished": [], "failed": []}

        states = cls._job_step_state_index(job_steps)
        finished = [step_id for step_id in candidates if states.get(step_id, {}).get("finished")]
        failed = [step_id for step_id in candidates if states.get(step_id, {}).get("failed")]
        if finished and not failed and len(finished) == len(candidates):
            status = "verified_by_runtime_probe"
        elif failed and not finished:
            status = "probe_failed"
        elif finished or failed:
            status = "partially_verified"
        else:
            status = "planned_not_observed"
        return {
            "status": status,
            "step_ids": candidates,
            "finished": finished,
            "failed": failed,
        }

    @staticmethod
    def _merge_backend_counts(job_steps: dict[str, Any]) -> dict[str, int]:
        rows = job_steps.get("steps", []) if isinstance(job_steps, dict) else []
        merged: dict[str, int] = {}
        for row in rows:
            if not isinstance(row, dict) or str(row.get("event_type") or "") != "step.finished":
                continue
            data = row.get("data") if isinstance(row.get("data"), dict) else {}
            summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
            backend_counts = summary.get("backend_counts") if isinstance(summary.get("backend_counts"), dict) else {}
            for key, value in backend_counts.items():
                try:
                    count = int(value)
                except Exception:
                    continue
                merged[str(key)] = max(merged.get(str(key), 0), count)
        return merged

    @staticmethod
    def _playbook_metrics(playbook_yaml: str) -> dict[str, Any]:
        try:
            parsed = yaml.safe_load(playbook_yaml or "") or {}
        except Exception:
            return {}
        if not isinstance(parsed, dict):
            return {}
        defaults = parsed.get("defaults") if isinstance(parsed.get("defaults"), dict) else {}
        step_rows = SeedAgentService._playbook_step_rows(playbook_yaml)
        steps = parsed.get("steps") if isinstance(parsed.get("steps"), list) else []
        actions = [str(row.get("action") or "") for row in step_rows]
        selector = defaults.get("selector") if isinstance(defaults, dict) else {}
        if not isinstance(selector, dict) or not selector:
            candidate_selectors: list[dict[str, Any]] = []
            for row, step in zip(step_rows, steps):
                if not isinstance(step, dict):
                    continue
                step_selector = row.get("selector")
                if not isinstance(step_selector, dict) or not step_selector:
                    continue
                if str(row.get("action") or "") in _RISKY_PLAYBOOK_ACTIONS:
                    selector = dict(step_selector)
                    break
                candidate_selectors.append(dict(step_selector))
            else:
                if candidate_selectors:
                    selector = candidate_selectors[0]
        tool_usage_summary = SeedAgentService._tool_usage_summary(step_rows)
        rollback_recorded = any(
            action in {"bgp_withdraw_prefix"}
            or (action == "inject_fault" and isinstance(step, dict) and str(step.get("fault_type") or "").strip().lower() in {"reset", "clear", "restore"})
            for action, step in ((str(step.get("action") or ""), step) for step in steps if isinstance(step, dict))
        )
        rollback_expected = any(action in {"inject_fault", "bgp_announce_prefix"} for action in actions)
        return {
            "selected_scope": selector if isinstance(selector, dict) else {},
            "action_count": len(actions),
            "actions": actions,
            "risky_action_count": sum(1 for action in actions if action in _RISKY_PLAYBOOK_ACTIONS),
            "tool_usage_summary": tool_usage_summary,
            "ops_exec_count": int(tool_usage_summary["ops_exec"]["count"]),
            "ops_logs_count": int(tool_usage_summary["ops_logs"]["count"]),
            "routing_action_count": int(tool_usage_summary["routing"]["count"]),
            "high_level_action_count": int(tool_usage_summary["high_level"]["count"]),
            "step_rows": step_rows,
            "rollback_expected": rollback_expected,
            "rollback_recorded": rollback_recorded,
        }

    @staticmethod
    def _summarize_backlog(*, run_status: str, terminal_status: str, compiled: CompiledPlanResponse, summary: dict[str, Any]) -> list[dict[str, Any]]:
        backlog: list[dict[str, Any]] = []
        if run_status != "ok":
            backlog.append(
                {
                    "severity": "high",
                    "failure_type": "execution_failure",
                    "suspected_root_cause": f"job_status={terminal_status}",
                    "recommended_fix": "inspect job steps, artifacts, and runtime selector scope before retrying",
                    "owner": "unassigned",
                }
            )
        if bool(compiled.fallback_used):
            backlog.append(
                {
                    "severity": "medium",
                    "failure_type": "planner_fallback",
                    "suspected_root_cause": "llm planner unavailable or generated invalid/policy-violating playbook",
                    "recommended_fix": "improve planner grounding, runtime context, or task-specific fallback templates",
                    "owner": "unassigned",
                }
            )
        if summary.get("rollback_expected") and not summary.get("rollback_recorded"):
            backlog.append(
                {
                    "severity": "high",
                    "failure_type": "missing_rollback",
                    "suspected_root_cause": "playbook mutated runtime state without an explicit rollback step",
                    "recommended_fix": "add rollback action and post-rollback verification to the workflow",
                    "owner": "unassigned",
                }
            )
        return backlog

    @staticmethod
    def _timeline_summary(job_steps: dict[str, Any], *, limit: int = 24) -> list[dict[str, Any]]:
        rows = job_steps.get("steps", []) if isinstance(job_steps, dict) else []
        timeline: list[dict[str, Any]] = []
        for row in rows[: max(1, int(limit))]:
            if not isinstance(row, dict):
                continue
            timeline.append(
                {
                    "step_id": row.get("step_id"),
                    "step_name": row.get("step_name"),
                    "event_type": row.get("event_type"),
                    "message": row.get("message"),
                }
            )
        return timeline

    @staticmethod
    def _scope_reason(*, scale_hint: str, selected_scope: dict[str, Any]) -> str:
        if selected_scope:
            if scale_hint == "small":
                return "small topology; selector-scoped execution chosen for bounded verification."
            return f"{scale_hint} topology; selector-first execution chosen to control runtime scope."
        if scale_hint == "small":
            return "small topology; full-inventory inspection is acceptable."
        return f"{scale_hint} topology; playbook used broad scope, so selector refinement may improve efficiency."

    @classmethod
    def _error_summary(
        cls,
        *,
        run_status: str,
        terminal_status: str,
        compiled: CompiledPlanResponse,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        summary = dict(extra or {})
        summary.setdefault("planner_mode", compiled.planner_mode)
        summary.setdefault("verification_status", "failed")
        summary["unresolved_issues"] = cls._summarize_backlog(
            run_status=run_status,
            terminal_status=terminal_status,
            compiled=compiled,
            summary=summary,
        )
        return summary

    def _task_error_payload(self, *, canonical_tool: str, invoked_tool: str | None, error: Exception) -> dict[str, Any]:
        response_meta = self._response_meta(canonical_tool=canonical_tool, invoked_tool=invoked_tool)
        return {
            "request_id": str(uuid.uuid4()),
            "status": "error",
            "warnings": [],
            "errors": [str(error)],
            "api_version": "seed_agent.v2",
            "service_surface": "seed_agent_mcp",
            "agent_core": "seed-agent",
            **response_meta,
            "session": None,
            "questions": [],
            "proposed_plan": {},
            "execution": {},
            "report_summary": {},
        }

    def _get_task_orchestrator(self) -> TaskOrchestrator:
        if self._task_orchestrator is None:
            self._task_orchestrator = TaskOrchestrator(run_ops_callable=self.run_ops)
        return self._task_orchestrator

    def _build_fallback_plan(
        self,
        *,
        request_id: str,
        request: str,
        workspace_name: str,
        attach_output_dir: str | None,
        attach_name_regex: str | None,
        policy_profile: str,
        follow_job: bool,
        download_artifacts: bool,
        artifacts_dir: str,
        fallback_reason: str,
        preferred_fallback_playbook: str | None = None,
        inherited_warnings: list[str] | None = None,
        response_meta: dict[str, Any] | None = None,
    ) -> CompiledPlanResponse:
        playbook_candidate = str(preferred_fallback_playbook or "").strip()
        if playbook_candidate:
            candidate_path = Path(playbook_candidate)
            if not candidate_path.is_absolute():
                candidate_path = _repo_root() / candidate_path
            if candidate_path.is_file():
                playbook_yaml = candidate_path.read_text(encoding="utf-8")
                fallback = CompiledPlanResponse(
                    request_id=request_id,
                    status="ok",
                    warnings=list(inherited_warnings or []),
                    errors=[],
                    planner_mode="template_fallback",
                    playbook_yaml=playbook_yaml,
                    workspace=WorkspacePlan(name=workspace_name),
                    policy={"policy_profile": policy_profile},
                    fallback_used=True,
                    follow_job=bool(follow_job),
                    download_artifacts=bool(download_artifacts),
                    artifacts_dir=str(artifacts_dir or "./seedops_artifacts"),
                    notes=[
                        f"Task-scoped fallback playbook loaded from {candidate_path}.",
                        f"Fallback reason: {fallback_reason}",
                    ],
                )
                if attach_output_dir:
                    fallback.workspace.attach = WorkspaceAttachHint(
                        type="compose",
                        output_dir=os.path.abspath(str(attach_output_dir)),
                    )
                elif attach_name_regex:
                    fallback.workspace.attach = WorkspaceAttachHint(
                        type="labels",
                        name_regex=str(attach_name_regex),
                    )
                fallback.policy = {**fallback.policy, **check_playbook_policy(fallback.playbook_yaml or "", policy_profile)}
                if response_meta is not None:
                    fallback.canonical_tool = str(response_meta.get("canonical_tool") or fallback.canonical_tool)
                    fallback.deprecated_alias_used = bool(response_meta.get("deprecated_alias_used"))
                    fallback.deprecations = list(response_meta.get("deprecations") or [])
                return fallback

        fallback = self._fallback_planner(
            request_id=request_id,
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            fallback_reason=fallback_reason,
        )
        fallback.follow_job = bool(follow_job)
        fallback.download_artifacts = bool(download_artifacts)
        fallback.artifacts_dir = str(artifacts_dir or fallback.artifacts_dir)
        fallback.warnings.extend(list(inherited_warnings or []))
        fallback.policy = {**fallback.policy, **check_playbook_policy(fallback.playbook_yaml or "", policy_profile)}

        if response_meta is not None:
            fallback.canonical_tool = str(response_meta.get("canonical_tool") or fallback.canonical_tool)
            fallback.deprecated_alias_used = bool(response_meta.get("deprecated_alias_used"))
            fallback.deprecations = list(response_meta.get("deprecations") or [])
        return fallback

    def policy_check(
        self,
        *,
        command: str,
        policy_profile: str = "read_only",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        profile = resolve_policy_profile(policy_profile)
        allowed, reason, requires_confirmation = evaluate_command_policy(command, profile)
        response_meta = self._response_meta(canonical_tool="seed_agent_policy_check", invoked_tool=invoked_tool)
        payload = PolicyCheckResponse(
            request_id=str(uuid.uuid4()),
            status="ok" if allowed else "blocked",
            warnings=[],
            errors=[] if allowed else [reason],
            **response_meta,
            command=str(command or ""),
            policy_profile=profile,
            allowed=allowed,
            reason=reason,
            requires_confirmation=requires_confirmation,
        )
        return payload.model_dump()

    def compile_playbook(
        self,
        *,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: VisibilityMode | None = "runtime_full",
        request_id: str | None = None,
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str | None = "./seedops_artifacts",
        preferred_fallback_playbook: str | None = None,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        rid = request_id or str(uuid.uuid4())
        profile = resolve_policy_profile(policy_profile)
        visibility_mode = cast(VisibilityMode, visibility_mode or "runtime_full")
        artifacts_dir = str(artifacts_dir or "./seedops_artifacts")
        warnings: list[str] = []
        response_meta = self._response_meta(canonical_tool="seed_agent_plan", invoked_tool=invoked_tool)
        planner_context: dict[str, Any] = {}
        api_for_context: SeedOpsAPI | None = None

        if profile == "read_only" and any(hint in request.lower() for hint in _RISKY_REQUEST_HINTS):
            blocked = CompiledPlanResponse(
                request_id=rid,
                status="blocked",
                warnings=[],
                errors=["Request contains risky intent that is blocked by read_only policy."],
                **response_meta,
                planner_mode="template_fallback",
                workspace=WorkspacePlan(name=workspace_name),
                policy={
                    "policy_profile": profile,
                    "allowed": False,
                    "blocked_reasons": ["risky intent in request"],
                    "actions_checked": [],
                    "requires_confirmation": False,
                },
                fallback_used=False,
                follow_job=bool(follow_job),
                download_artifacts=bool(download_artifacts),
                artifacts_dir=str(artifacts_dir),
                notes=[],
            )
            return blocked.model_dump()

        capabilities: dict[str, Any] = {}
        try:
            api_for_context = self._api_factory()
            capabilities = api_for_context.seedops_capabilities()
        except Exception as exc:
            warnings.append(f"Unable to fetch seedops capabilities: {exc}")

        if api_for_context is not None and (
            attach_output_dir
            or attach_name_regex
            or self._find_workspace_id(api_for_context, workspace_name) is not None
        ):
            try:
                api = api_for_context or self._api_factory()
                _, _executor_context, planner_context = self._ensure_workspace_context(
                    api,
                    workspace_name=workspace_name,
                    attach_output_dir=attach_output_dir,
                    attach_name_regex=attach_name_regex,
                    visibility_mode=visibility_mode,
                    create_if_missing=bool(attach_output_dir or attach_name_regex),
                )
            except Exception as exc:
                warnings.append(f"Unable to fetch runtime context: {exc}")

        llm_error: Exception | None = None
        try:
            llm_plan = self._llm_planner(
                request=request,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                policy_profile=profile,
                capabilities=capabilities,
                runtime_context=planner_context,
            )
            compiled = CompiledPlanResponse(
                request_id=rid,
                status="ok",
                warnings=list(warnings),
                errors=[],
                **response_meta,
                planner_mode="llm_primary",
                playbook_yaml=llm_plan.playbook_yaml,
                workspace=llm_plan.workspace,
                policy={"policy_profile": profile},
                fallback_used=False,
                follow_job=bool(follow_job),
                download_artifacts=bool(download_artifacts),
                artifacts_dir=str(artifacts_dir or llm_plan.artifacts_dir),
                notes=list(llm_plan.notes or []),
            )
        except Exception as exc:
            llm_error = exc
            compiled = self._build_fallback_plan(
                request_id=rid,
                request=request,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                policy_profile=profile,
                follow_job=follow_job,
                download_artifacts=download_artifacts,
                artifacts_dir=str(artifacts_dir),
                fallback_reason=str(exc),
                preferred_fallback_playbook=preferred_fallback_playbook,
                inherited_warnings=warnings,
                response_meta=response_meta,
            )

        if compiled.planner_mode == "llm_primary":
            normalized_yaml, normalization_warnings = _normalize_llm_playbook_yaml(
                compiled.playbook_yaml or "",
                request=request,
                runtime_context=planner_context,
            )
            if normalized_yaml != (compiled.playbook_yaml or ""):
                compiled.playbook_yaml = normalized_yaml
            if normalization_warnings:
                compiled.warnings.extend(normalization_warnings)

        policy_eval = check_playbook_policy(compiled.playbook_yaml or "", profile)
        compiled.policy = {**compiled.policy, **policy_eval}

        if not bool(policy_eval.get("allowed", False)) and compiled.planner_mode == "llm_primary":
            # Deterministic downgrade when LLM plan violates read-only policy.
            fallback = self._build_fallback_plan(
                request_id=rid,
                request=request,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                policy_profile=profile,
                follow_job=follow_job,
                download_artifacts=download_artifacts,
                artifacts_dir=str(artifacts_dir),
                fallback_reason="LLM plan violated policy",
                preferred_fallback_playbook=preferred_fallback_playbook,
                inherited_warnings=compiled.warnings,
                response_meta=response_meta,
            )
            fallback.warnings.append("LLM plan violated policy; switched to template fallback.")
            compiled = fallback

        if llm_error is not None and compiled.planner_mode == "template_fallback":
            compiled.warnings.append(f"LLM planner unavailable: {llm_error}")

        if compiled.status == "ok" and not bool(compiled.policy.get("allowed", False)):
            compiled.status = "blocked"
            blocked_reasons = list(compiled.policy.get("blocked_reasons") or [])
            compiled.errors.extend(blocked_reasons or ["policy blocked generated playbook"]) 

        if compiled.status == "ok" and compiled.workspace is None:
            compiled.status = "error"
            compiled.errors.append("compiled workspace is missing")

        return compiled.model_dump()

    def run_ops(
        self,
        *,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: VisibilityMode | None = "runtime_full",
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str | None = "./seedops_artifacts",
        preferred_fallback_playbook: str | None = None,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        rid = str(uuid.uuid4())
        visibility_mode = cast(VisibilityMode, visibility_mode or "runtime_full")
        artifacts_dir = str(artifacts_dir or "./seedops_artifacts")
        response_meta = self._response_meta(canonical_tool="seed_agent_run", invoked_tool=invoked_tool)
        compiled_dict = self.compile_playbook(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            visibility_mode=visibility_mode,
            request_id=rid,
            follow_job=follow_job,
            download_artifacts=download_artifacts,
            artifacts_dir=artifacts_dir,
            preferred_fallback_playbook=preferred_fallback_playbook,
        )
        compiled = CompiledPlanResponse.model_validate(compiled_dict)

        if compiled.status != "ok":
            backlog = self._summarize_backlog(
                run_status=compiled.status,
                terminal_status="not_started",
                compiled=compiled,
                summary={},
            )
            resp = OpsRunResponse(
                request_id=rid,
                status=compiled.status,
                warnings=list(compiled.warnings),
                errors=list(compiled.errors),
                **response_meta,
                compiled_plan=compiled,
                job={},
                artifacts={},
                summary={
                    "message": "Execution skipped due to plan status.",
                    "planner_mode": compiled.planner_mode,
                    "verification_status": "not_started",
                    "unresolved_issues": backlog,
                },
            )
            return resp.model_dump()

        try:
            api = self._api_factory()
        except Exception as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="upstream_error",
                warnings=list(compiled.warnings),
                errors=[f"failed to initialize SeedOps API: {exc}"],
                **response_meta,
                compiled_plan=compiled,
                summary=self._error_summary(
                    run_status="upstream_error",
                    terminal_status="api_init_failed",
                    compiled=compiled,
                ),
            )
            return resp.model_dump()

        try:
            workspace = compiled.workspace or WorkspacePlan(name=workspace_name)
            executor_context: dict[str, Any] = {}
            if workspace.attach is not None:
                if workspace.attach.type == "compose":
                    workspace_id, executor_context, _planner_context = self._ensure_workspace_context(
                        api,
                        workspace_name=workspace.name,
                        attach_output_dir=workspace.attach.output_dir,
                        attach_name_regex=None,
                        visibility_mode=visibility_mode,
                    )
                else:
                    workspace_id, executor_context, _planner_context = self._ensure_workspace_context(
                        api,
                        workspace_name=workspace.name,
                        attach_output_dir=None,
                        attach_name_regex=workspace.attach.name_regex,
                        visibility_mode=visibility_mode,
                    )
                    if workspace.attach.label_prefix and isinstance(executor_context.get("attach"), dict):
                        executor_context["attach"]["label_prefix"] = workspace.attach.label_prefix
            else:
                workspace_id = self._ensure_workspace(api, workspace.name)
                executor_context = {
                    "workspace_id": workspace_id,
                    "visibility_mode": visibility_mode,
                }

            validation = api.playbook_validate(compiled.playbook_yaml or "")
            if not bool(validation.get("valid", False)):
                validation_error = str(validation.get("error") or "invalid playbook")
                if compiled.planner_mode == "llm_primary":
                    fallback = self._build_fallback_plan(
                        request_id=rid,
                        request=request,
                        workspace_name=workspace_name,
                        attach_output_dir=attach_output_dir,
                        attach_name_regex=attach_name_regex,
                        policy_profile=resolve_policy_profile(policy_profile),
                        follow_job=compiled.follow_job,
                        download_artifacts=compiled.download_artifacts,
                        artifacts_dir=compiled.artifacts_dir,
                        fallback_reason=f"LLM playbook validation failed: {validation_error}",
                        preferred_fallback_playbook=preferred_fallback_playbook,
                        inherited_warnings=compiled.warnings,
                    )
                    fallback.canonical_tool = compiled.canonical_tool
                    fallback.deprecated_alias_used = compiled.deprecated_alias_used
                    fallback.deprecations = list(compiled.deprecations)
                    fallback.warnings.append(
                        f"LLM playbook failed SeedOps validation ({validation_error}); switched to template fallback."
                    )
                    if fallback.status == "ok" and not bool(fallback.policy.get("allowed", False)):
                        fallback.status = "blocked"
                        blocked_reasons = list(fallback.policy.get("blocked_reasons") or [])
                        fallback.errors.extend(blocked_reasons or ["policy blocked generated playbook"])

                    if fallback.status != "ok":
                        resp = OpsRunResponse(
                            request_id=rid,
                            status=fallback.status,
                            warnings=list(fallback.warnings),
                            errors=list(fallback.errors),
                            **response_meta,
                            compiled_plan=fallback,
                            job={},
                            artifacts={},
                            summary=self._error_summary(
                            run_status=fallback.status,
                            terminal_status="validation_blocked",
                            compiled=fallback,
                            extra={"validation": validation, "message": "Execution skipped due to fallback plan status."},
                            ),
                        )
                        return resp.model_dump()

                    fallback_validation = api.playbook_validate(fallback.playbook_yaml or "")
                    if not bool(fallback_validation.get("valid", False)):
                        resp = OpsRunResponse(
                            request_id=rid,
                            status="error",
                            warnings=list(fallback.warnings),
                            errors=[
                                "playbook validation failed after fallback: "
                                f"{fallback_validation.get('error') or 'invalid fallback playbook'}"
                            ],
                            **response_meta,
                            compiled_plan=fallback,
                            summary=self._error_summary(
                                run_status="error",
                                terminal_status="fallback_validation_failed",
                                compiled=fallback,
                                extra={"validation": validation, "fallback_validation": fallback_validation},
                            ),
                        )
                        return resp.model_dump()
                    compiled = fallback
                    validation = fallback_validation
                else:
                    resp = OpsRunResponse(
                        request_id=rid,
                        status="error",
                        warnings=list(compiled.warnings),
                        errors=[f"playbook validation failed: {validation_error}"],
                        **response_meta,
                        compiled_plan=compiled,
                        summary=self._error_summary(
                            run_status="error",
                            terminal_status="validation_failed",
                            compiled=compiled,
                            extra={"validation": validation},
                        ),
                    )
                    return resp.model_dump()

            run_result, terminal_status, final_job, job_steps, retry_count = self._run_compiled_playbook(
                api,
                workspace_id=workspace_id,
                playbook_yaml=compiled.playbook_yaml or "",
                follow_job=compiled.follow_job,
                warnings=compiled.warnings,
            )
            job_id = str(run_result.get("job_id") or "")
            if not job_id:
                raise SeedOpsError("playbook_run did not return job_id")

            if compiled.follow_job and terminal_status in {"failed", "canceled"} and compiled.planner_mode == "llm_primary":
                fallback = self._build_fallback_plan(
                    request_id=rid,
                    request=request,
                    workspace_name=workspace_name,
                    attach_output_dir=attach_output_dir,
                    attach_name_regex=attach_name_regex,
                    policy_profile=resolve_policy_profile(policy_profile),
                    follow_job=compiled.follow_job,
                    download_artifacts=compiled.download_artifacts,
                    artifacts_dir=compiled.artifacts_dir,
                    fallback_reason=f"LLM playbook runtime failed with status={terminal_status}",
                    preferred_fallback_playbook=preferred_fallback_playbook,
                    inherited_warnings=compiled.warnings,
                )
                fallback.canonical_tool = compiled.canonical_tool
                fallback.deprecated_alias_used = compiled.deprecated_alias_used
                fallback.deprecations = list(compiled.deprecations)
                fallback.warnings.append(
                    f"LLM playbook runtime failed (status={terminal_status}); switched to template fallback."
                )

                if fallback.status == "ok" and not bool(fallback.policy.get("allowed", False)):
                    fallback.status = "blocked"
                    blocked_reasons = list(fallback.policy.get("blocked_reasons") or [])
                    fallback.errors.extend(blocked_reasons or ["policy blocked generated playbook"])

                if fallback.status != "ok":
                    resp = OpsRunResponse(
                        request_id=rid,
                        status=fallback.status,
                        warnings=list(fallback.warnings),
                        errors=list(fallback.errors),
                        **response_meta,
                        compiled_plan=fallback,
                        job={
                            "run": run_result,
                            "final": final_job,
                            "steps": job_steps,
                        },
                        artifacts={},
                        summary=self._error_summary(
                            run_status=fallback.status,
                            terminal_status=terminal_status,
                            compiled=fallback,
                            extra={"message": "Execution failed and fallback plan was not runnable."},
                        ),
                    )
                    return resp.model_dump()

                fallback_validation = api.playbook_validate(fallback.playbook_yaml or "")
                if not bool(fallback_validation.get("valid", False)):
                    resp = OpsRunResponse(
                        request_id=rid,
                        status="error",
                        warnings=list(fallback.warnings),
                        errors=[
                            "fallback playbook validation failed after runtime retry trigger: "
                            f"{fallback_validation.get('error') or 'invalid fallback playbook'}"
                        ],
                        **response_meta,
                        compiled_plan=fallback,
                        summary=self._error_summary(
                            run_status="error",
                            terminal_status="fallback_validation_failed",
                            compiled=fallback,
                            extra={"fallback_validation": fallback_validation},
                        ),
                    )
                    return resp.model_dump()

                compiled = fallback
                run_result, terminal_status, final_job, job_steps, retry_count = self._run_compiled_playbook(
                    api,
                    workspace_id=workspace_id,
                    playbook_yaml=compiled.playbook_yaml or "",
                    follow_job=compiled.follow_job,
                    warnings=compiled.warnings,
                )
                job_id = str(run_result.get("job_id") or "")
                if not job_id:
                    raise SeedOpsError("playbook_run did not return job_id")

            artifacts = api.artifacts_list(job_id, limit=200)
            downloaded: list[dict[str, Any]] = []
            if compiled.download_artifacts:
                downloaded = self._download_artifacts(
                    api,
                    artifacts=artifacts,
                    out_dir=compiled.artifacts_dir,
                    chunk_bytes=65536,
                )

            status = "ok"
            errors: list[str] = []
            if compiled.follow_job and terminal_status not in {"succeeded", "succeeded_with_errors"}:
                status = "error"
                errors.append(f"job finished with status: {terminal_status}")

            playbook_metrics = self._playbook_metrics(compiled.playbook_yaml or "")
            inventory_summary = executor_context.get("inventory_summary", {}) if isinstance(executor_context, dict) else {}
            scale_hint = str(inventory_summary.get("scale_hint") or "unknown")
            selected_scope = playbook_metrics.get("selected_scope") if isinstance(playbook_metrics.get("selected_scope"), dict) else {}
            artifact_rows = artifacts.get("artifacts", []) if isinstance(artifacts, dict) else []
            workspace_visibility = (
                executor_context.get("workspace_visibility")
                if isinstance(executor_context.get("workspace_visibility"), dict)
                else {}
            )
            allowed_selector = (
                dict(workspace_visibility.get("allowed_selector") or {})
                if isinstance(workspace_visibility.get("allowed_selector"), dict)
                else {}
            )
            redacted_fields = (
                [str(field) for field in workspace_visibility.get("redacted_fields") or [] if str(field or "").strip()]
                if isinstance(workspace_visibility.get("redacted_fields"), list)
                else []
            )
            risky_actions = [
                action for action in playbook_metrics.get("actions", []) if action in _RISKY_PLAYBOOK_ACTIONS
            ]
            backend_counts = self._merge_backend_counts(job_steps)
            dashboard_reachability = self._dashboard_reachability(
                step_rows=list(playbook_metrics.get("step_rows") or []),
                job_steps=job_steps,
            )
            if not compiled.follow_job:
                verification_status = "not_followed"
            elif terminal_status in {"succeeded", "succeeded_with_errors"}:
                verification_status = (
                    "verified_with_warnings"
                    if playbook_metrics.get("rollback_expected") and not playbook_metrics.get("rollback_recorded")
                    else "verified"
                )
            else:
                verification_status = "failed"

            summary = {
                "workspace_id": workspace_id,
                "job_id": job_id,
                "job_status": terminal_status,
                "retry_count": retry_count,
                "latency_seconds": round(time.monotonic() - started_at, 3),
                "planner_mode": compiled.planner_mode,
                "fallback_used": bool(compiled.fallback_used),
                "artifact_count": len(artifacts.get("artifacts") or []),
                "downloaded_count": len(downloaded),
                "artifact_names": [str(row.get("name") or "") for row in artifact_rows if isinstance(row, dict)],
                "environment_snapshot": executor_context,
                "runtime_scale": inventory_summary.get("total_nodes"),
                "scale_hint": scale_hint,
                "visibility_mode": visibility_mode,
                "attach_type": str((executor_context.get("attach") or {}).get("type") or ""),
                "allowed_selector": allowed_selector,
                "redacted_fields": redacted_fields,
                "selected_scope": selected_scope,
                "selected_scope_reason": self._scope_reason(
                    scale_hint=scale_hint,
                    selected_scope=selected_scope if isinstance(selected_scope, dict) else {},
                ),
                "action_count": playbook_metrics.get("action_count", 0),
                "actions": playbook_metrics.get("actions", []),
                "tool_usage_summary": playbook_metrics.get("tool_usage_summary", {}),
                "ops_exec_count": playbook_metrics.get("ops_exec_count", 0),
                "ops_logs_count": playbook_metrics.get("ops_logs_count", 0),
                "routing_action_count": playbook_metrics.get("routing_action_count", 0),
                "high_level_action_count": playbook_metrics.get("high_level_action_count", 0),
                "risky_action_count": playbook_metrics.get("risky_action_count", 0),
                "risky_actions": risky_actions,
                "dashboard_reachability": dashboard_reachability,
                "backend_counts": backend_counts,
                "rollback_expected": bool(playbook_metrics.get("rollback_expected")),
                "rollback_recorded": bool(playbook_metrics.get("rollback_recorded")),
                "rollback_status": (
                    "verified"
                    if playbook_metrics.get("rollback_expected") and playbook_metrics.get("rollback_recorded") and verification_status == "verified"
                    else "missing"
                    if playbook_metrics.get("rollback_expected") and not playbook_metrics.get("rollback_recorded")
                    else "not_required"
                ),
                "verification_status": verification_status,
                "changed_state": {
                    "mutated_runtime": bool(playbook_metrics.get("risky_action_count", 0)),
                    "attached_runtime": bool(executor_context.get("attach")),
                },
                "action_timeline": self._timeline_summary(job_steps),
            }
            summary["unresolved_issues"] = self._summarize_backlog(
                run_status=status,
                terminal_status=terminal_status,
                compiled=compiled,
                summary=summary,
            )

            resp = OpsRunResponse(
                request_id=rid,
                status=status,
                warnings=list(compiled.warnings),
                errors=errors,
                **response_meta,
                compiled_plan=compiled,
                job={
                    "run": run_result,
                    "final": final_job,
                    "steps": job_steps,
                },
                artifacts={
                    "list": artifacts,
                    "downloaded": downloaded,
                },
                summary=summary,
            )
            return resp.model_dump()
        except TimeoutError as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="timeout",
                warnings=list(compiled.warnings),
                errors=[str(exc)],
                **response_meta,
                compiled_plan=compiled,
                summary=self._error_summary(
                    run_status="timeout",
                    terminal_status="timeout",
                    compiled=compiled,
                ),
            )
            return resp.model_dump()
        except SeedOpsError as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="upstream_error",
                warnings=list(compiled.warnings),
                errors=[str(exc)],
                **response_meta,
                compiled_plan=compiled,
                summary=self._error_summary(
                    run_status="upstream_error",
                    terminal_status="seedops_error",
                    compiled=compiled,
                ),
            )
            return resp.model_dump()
        except Exception as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="error",
                warnings=list(compiled.warnings),
                errors=[str(exc)],
                **response_meta,
                compiled_plan=compiled,
                summary=self._error_summary(
                    run_status="error",
                    terminal_status="exception",
                    compiled=compiled,
                ),
            )
            return resp.model_dump()

    def download_artifacts(
        self,
        *,
        job_id: str,
        out_dir: str = "./seedops_artifacts",
        limit: int = 200,
        chunk_bytes: int = 65536,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        rid = str(uuid.uuid4())
        response_meta = self._response_meta(canonical_tool="seed_agent_artifacts_download", invoked_tool=invoked_tool)
        try:
            api = self._api_factory()
            artifacts = api.artifacts_list(job_id, limit=int(limit))
            downloaded = self._download_artifacts(
                api,
                artifacts=artifacts,
                out_dir=out_dir,
                chunk_bytes=int(chunk_bytes),
            )
            payload = ArtifactsDownloadResponse(
                request_id=rid,
                status="ok",
                warnings=[],
                errors=[],
                **response_meta,
                job_id=job_id,
                out_dir=str(out_dir),
                downloaded=downloaded,
            )
            return payload.model_dump()
        except SeedOpsError as exc:
            payload = ArtifactsDownloadResponse(
                request_id=rid,
                status="upstream_error",
                warnings=[],
                errors=[str(exc)],
                **response_meta,
                job_id=job_id,
                out_dir=str(out_dir),
                downloaded=[],
            )
            return payload.model_dump()
        except Exception as exc:
            payload = ArtifactsDownloadResponse(
                request_id=rid,
                status="error",
                warnings=[],
                errors=[str(exc)],
                **response_meta,
                job_id=job_id,
                out_dir=str(out_dir),
                downloaded=[],
            )
            return payload.model_dump()

    def task_catalog(
        self,
        *,
        track: str = "all",
        baseline: str = "all",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_catalog",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_catalog(
                track=track,
                baseline=baseline,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_catalog",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_begin(
        self,
        *,
        task_id: str,
        objective: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        context_json: str = "{}",
        visibility_mode: VisibilityMode | None = "runtime_full",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        visibility_mode = cast(VisibilityMode, visibility_mode or "runtime_full")
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_begin",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_begin(
                task_id=task_id,
                objective=objective,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                context_json=context_json,
                visibility_mode=visibility_mode,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_begin",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_reply(
        self,
        *,
        session_id: str,
        answers_json: str,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_reply",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_reply(
                session_id=session_id,
                answers_json=answers_json,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_reply",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_execute(
        self,
        *,
        session_id: str,
        approval_token: str | None = None,
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str | None = "./seedops_artifacts",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        artifacts_dir = str(artifacts_dir or "./seedops_artifacts")
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_execute",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_execute(
                session_id=session_id,
                approval_token=approval_token,
                follow_job=follow_job,
                download_artifacts=download_artifacts,
                artifacts_dir=artifacts_dir,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_execute",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_status(
        self,
        *,
        session_id: str,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_status",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_status(
                session_id=session_id,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_status",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def _ensure_workspace(self, api: SeedOpsAPI, workspace_name: str) -> str:
        existing = self._find_workspace_id(api, workspace_name)
        if existing is not None:
            return existing

        created = api.workspace_create(workspace_name)
        workspace_id = str(created.get("workspace_id") or "")
        if not workspace_id:
            raise SeedOpsError("workspace_create did not return workspace_id")
        return workspace_id

    def _follow_job(
        self,
        api: SeedOpsAPI,
        job_id: str,
        *,
        poll_interval_seconds: float = 0.5,
        timeout_seconds: float = 300.0,
    ) -> tuple[str, dict[str, Any], dict[str, Any]]:
        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        while True:
            current = api.job_get(job_id)
            job = current.get("job") if isinstance(current, dict) else {}
            status = str((job or {}).get("status") or "")
            if status in _TERMINAL_JOB_STATUSES:
                steps = api.job_steps_list(job_id, since_step_id=0, limit=200)
                return status, current, steps
            if time.monotonic() > deadline:
                raise TimeoutError(f"job follow timed out for job_id={job_id}, status={status}")
            self._sleep(max(0.1, float(poll_interval_seconds)))

    def _run_compiled_playbook(
        self,
        api: SeedOpsAPI,
        *,
        workspace_id: str,
        playbook_yaml: str,
        follow_job: bool,
        warnings: list[str],
        max_restart_retries: int = 1,
    ) -> tuple[dict[str, Any], str, dict[str, Any], dict[str, Any], int]:
        run_result: dict[str, Any] = {}
        final_job: dict[str, Any] = {}
        job_steps: dict[str, Any] = {}
        terminal_status = "queued"
        retry_count = 0

        while True:
            run_result = api.playbook_run(workspace_id, playbook_yaml)
            job_id = str(run_result.get("job_id") or "")
            if not job_id:
                raise SeedOpsError("playbook_run did not return job_id")

            if follow_job:
                terminal_status, final_job, job_steps = self._follow_job(api, job_id)
            else:
                terminal_status = str((run_result.get("status") or "queued"))

            if follow_job and retry_count < int(max_restart_retries) and _is_server_restart_interrupt(terminal_status, final_job):
                retry_count += 1
                msg = _job_message(final_job) or "server restarted"
                warnings.append(f"SeedOps job interrupted ({msg}); retrying once.")
                self._sleep(0.5)
                continue
            break

        return run_result, terminal_status, final_job, job_steps, retry_count

    def _download_artifacts(
        self,
        api: SeedOpsAPI,
        *,
        artifacts: dict[str, Any],
        out_dir: str,
        chunk_bytes: int,
    ) -> list[dict[str, Any]]:
        rows = artifacts.get("artifacts", []) if isinstance(artifacts, dict) else []
        out_dir_abs = os.path.abspath(str(out_dir or "./seedops_artifacts"))
        os.makedirs(out_dir_abs, exist_ok=True)

        downloaded: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            artifact_id = str(row.get("artifact_id") or "")
            name = str(row.get("name") or "artifact").replace("/", "_")
            if not artifact_id:
                continue
            out_path = os.path.join(out_dir_abs, name)
            dl = api.download_artifact(artifact_id, out_path=out_path, chunk_bytes=int(chunk_bytes))
            downloaded.append(dl)
        return downloaded
