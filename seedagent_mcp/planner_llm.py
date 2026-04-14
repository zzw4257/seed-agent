from __future__ import annotations

import json
import os
from typing import Any

import yaml

from llm.provider import get_completion

from .models import LlmPlannerOutput, WorkspaceAttachHint, WorkspacePlan


class LlmPlannerError(RuntimeError):
    """Raised when the LLM planner cannot produce a valid plan."""


def _apply_explicit_workspace_overrides(
    parsed: dict[str, Any],
    *,
    workspace_name: str,
    attach_output_dir: str | None,
    attach_name_regex: str | None,
) -> dict[str, Any]:
    workspace = parsed.get("workspace")
    if not isinstance(workspace, dict):
        workspace = {}
        parsed["workspace"] = workspace

    if workspace_name:
        workspace["name"] = workspace_name

    if attach_output_dir:
        workspace["attach"] = {
            "type": "compose",
            "output_dir": os.path.abspath(str(attach_output_dir)),
            "label_prefix": "org.seedsecuritylabs.seedemu.meta.",
        }
    elif attach_name_regex:
        workspace["attach"] = {
            "type": "labels",
            "name_regex": str(attach_name_regex),
            "label_prefix": "org.seedsecuritylabs.seedemu.meta.",
        }

    return parsed


def _extract_json_block(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        raise LlmPlannerError("LLM planner returned an empty response")
    if raw.startswith("```"):
        chunks = raw.split("```")
        if len(chunks) >= 2:
            candidate = chunks[1]
            if candidate.lstrip().startswith("json"):
                candidate = candidate.lstrip()[4:]
            return candidate.strip()
    return raw


def _build_prompt(
    *,
    request: str,
    policy_profile: str,
    capabilities: dict[str, Any],
    runtime_context: dict[str, Any] | None = None,
) -> str:
    capabilities_json = json.dumps(capabilities or {}, ensure_ascii=False)
    runtime_context_json = json.dumps(runtime_context or {}, ensure_ascii=False)
    read_only_rules = ""
    if str(policy_profile).strip().lower() == "read_only":
        read_only_rules = (
            "For read_only policy, you must stay strictly observation-only.\n"
            "Allowed actions in read_only plans: workspace_refresh, inventory_list_nodes, "
            "ops_logs, routing_protocol_summary, routing_looking_glass, routing_bgp_summary, ping, traceroute, "
            "capture_evidence, pcap_capture, sleep.\n"
            "Do NOT emit inject_fault, bgp_announce_prefix, bgp_withdraw_prefix, or ops_exec unless the "
            "command is purely read-only diagnostics and clearly necessary.\n"
            "Prefer routing_protocol_summary and routing_looking_glass over routing_bgp_summary when routing evidence is needed.\n"
            "Prefer protocol-aware routing tools, ops_logs, inventory_list_nodes, and capture_evidence over shell commands.\n"
            "If the request asks for information only, do not plan any mutating or risky step.\n"
        )
    return (
        "You are the SeedAgent OPS planner. "
        "Produce ONLY strict JSON with no markdown.\n"
        "Output schema:\n"
        "{\n"
        "  \"workspace\": {\"name\": \"lab1\", \"attach\": {\"type\": \"compose|labels\", \"output_dir\": \"...\", \"name_regex\": \"...\", \"label_prefix\": \"org.seedsecuritylabs.seedemu.meta.\"} | null},\n"
        "  \"playbook_yaml\": \"<yaml string>\",\n"
        "  \"follow_job\": true,\n"
        "  \"download_artifacts\": false,\n"
        "  \"artifacts_dir\": \"./seedops_artifacts\",\n"
        "  \"notes\": [\"optional notes\"]\n"
        "}\n"
        "Policy profile is "
        f"'{policy_profile}'. Avoid risky/destructive operations for read_only policy.\n"
        f"{read_only_rules}"
        "Playbook YAML must use only these top-level keys: version, name, defaults, steps.\n"
        "Do NOT emit playbook_version, vars, description, or finally.\n"
        "Do NOT emit selector as a template string such as {{ origin_selector }}.\n"
        "Do NOT infer selector.asn from scenario/example IDs like A12, B29, or Y01; those are example names, not ASNs.\n"
        "If ASN scoping is needed, use only ASNs explicitly listed in runtime_context.inventory_summary.asns.\n"
        "Every selector must be a concrete YAML mapping.\n"
        "Place action arguments directly on the step object.\n"
        "Do NOT nest selector, prefix, protocol_id, table, command, seconds, or evidence_type under params.\n"
        "For prefix-hijacking requests: if policy is read_only, keep it observation-only; "
        "if policy is net_ops/danger, generate live lab actions with explicit rollback and post-check steps.\n"
        "Use the runtime context below to choose a bounded scope. "
        "The runtime context is intentionally redacted and does not expose output paths, container names, or node ids.\n"
        "Prefer node-level inspection for small inventories and selector-first or layered inspection for larger inventories.\n"
        "Available SeedOps capabilities (authoritative):\n"
        f"{capabilities_json}\n"
        "Runtime context (best-effort snapshot):\n"
        f"{runtime_context_json}\n"
        "User request:\n"
        f"{request}\n"
    )


def _parse_llm_payload(raw: str) -> dict[str, Any]:
    candidate = _extract_json_block(raw)
    try:
        parsed = json.loads(candidate)
    except Exception as json_exc:
        try:
            parsed = yaml.safe_load(candidate)
        except Exception as yaml_exc:
            raise LlmPlannerError(
                f"LLM output is not valid JSON: {json_exc}; YAML fallback also failed: {yaml_exc}"
            ) from yaml_exc
        if not isinstance(parsed, dict):
            raise LlmPlannerError(
                f"LLM output is not valid JSON: {json_exc}; YAML fallback returned {type(parsed).__name__}, expected object"
            ) from json_exc
        return parsed
    if not isinstance(parsed, dict):
        raise LlmPlannerError(f"LLM output root must be an object, got {type(parsed).__name__}")
    return parsed


def compile_llm_plan(
    *,
    request: str,
    workspace_name: str,
    attach_output_dir: str | None,
    attach_name_regex: str | None,
    policy_profile: str,
    capabilities: dict[str, Any],
    runtime_context: dict[str, Any] | None = None,
) -> LlmPlannerOutput:
    """Compile an OPS playbook plan using the configured LLM."""

    messages = [
        {
            "role": "system",
            "content": _build_prompt(
                request=request,
                policy_profile=policy_profile,
                capabilities=capabilities,
                runtime_context=runtime_context,
            ),
        },
        {"role": "user", "content": "Return JSON now."},
    ]

    try:
        raw = get_completion(messages)
    except Exception as exc:
        raise LlmPlannerError(f"LLM completion failed: {exc}") from exc

    parsed = _parse_llm_payload(raw)

    if isinstance(parsed, dict):
        parsed = _apply_explicit_workspace_overrides(
            parsed,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
        )

    try:
        plan = LlmPlannerOutput.model_validate(parsed)
    except Exception as exc:
        raise LlmPlannerError(f"LLM JSON failed schema validation: {exc}") from exc

    # Explicit API arguments override model-generated hints for determinism.
    workspace = WorkspacePlan(name=workspace_name or plan.workspace.name, attach=plan.workspace.attach)
    if attach_output_dir:
        workspace.attach = WorkspaceAttachHint(
            type="compose",
            output_dir=os.path.abspath(str(attach_output_dir)),
        )
    elif attach_name_regex:
        workspace.attach = WorkspaceAttachHint(
            type="labels",
            name_regex=str(attach_name_regex),
        )

    return LlmPlannerOutput(
        workspace=workspace,
        playbook_yaml=plan.playbook_yaml,
        follow_job=bool(plan.follow_job),
        download_artifacts=bool(plan.download_artifacts),
        artifacts_dir=plan.artifacts_dir,
        notes=list(plan.notes or []),
    )
