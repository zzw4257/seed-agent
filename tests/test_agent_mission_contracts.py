from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[3]
TASKS_DIR = REPO_ROOT / "examples" / "agent-missions" / "tasks"
PLAYBOOKS_DIR = REPO_ROOT / "examples" / "agent-missions" / "playbooks"

sys.path.insert(0, str(REPO_ROOT / "subrepos" / "seed-agent"))
sys.path.insert(0, str(REPO_ROOT / "mcp-server"))

from seedops.playbooks import parse_playbook_yaml
from task_engine.models import TaskDefinition


_PLACEHOLDER_RE = re.compile(r"{([a-zA-Z_][a-zA-Z0-9_]*)}")
_STAGE_ORDER = {"observe": 0, "analyze": 1, "act": 2, "verify": 3}
_MUTATING_ACTIONS = {"inject_fault", "bgp_announce_prefix", "bgp_withdraw_prefix"}


class _SafeFormatDict(dict[str, object]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _load_yaml(path: Path) -> dict:
    content = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    assert isinstance(content, dict), f"expected YAML object: {path}"
    return content


def _task_paths() -> list[Path]:
    return sorted(TASKS_DIR.glob("*.yaml"))


def _sample_value(input_id: str, *, options: list[str], pattern: str | None) -> str:
    if options:
        return str(options[0])
    if input_id == "attach_output_dir":
        return "examples/runtime/output"
    if input_id.endswith("_prefix") or "prefix" in input_id:
        return "10.150.0.0/24"
    if input_id.endswith("_asn") or input_id == "asn":
        return "151"
    if input_id.endswith("_minutes"):
        return "15"
    if input_id.endswith("_type"):
        return "packet_loss"
    if pattern:
        if "\\d" in pattern or "[0-9]" in pattern:
            return "151"
    return f"{input_id}-sample"


def _template_context(task: TaskDefinition) -> dict[str, object]:
    context: dict[str, object] = {
        "task_id": task.task_id,
        "title": task.title,
        "track": task.track,
        "baseline": task.baseline,
        "scenario_class": task.scenario_class,
        "objective": task.objective_template,
        "workspace_name": "contract-lab",
        "attach_output_dir": "examples/runtime/output",
        "attach_name_regex": "",
        "visibility_mode": "runtime_restricted",
    }
    for spec in task.required_inputs:
        if spec.required:
            context[spec.id] = _sample_value(spec.id, options=list(spec.options), pattern=spec.pattern)
    return context


def _parsed_playbooks(task: TaskDefinition) -> list[tuple[Path, object]]:
    parsed: list[tuple[Path, object]] = []
    for raw_path in task.fallback_playbooks:
        playbook_path = REPO_ROOT / raw_path
        assert playbook_path.exists(), f"missing playbook for {task.task_id}: {raw_path}"
        parsed.append((playbook_path, parse_playbook_yaml(playbook_path.read_text(encoding="utf-8"))))
    return parsed


def test_agent_mission_tasks_validate_and_render_cleanly():
    assert _task_paths(), "expected task files"

    for task_path in _task_paths():
        raw = _load_yaml(task_path)
        task = TaskDefinition.model_validate(raw)

        attach_inputs = [spec for spec in task.required_inputs if spec.id == "attach_output_dir"]
        assert attach_inputs, f"{task.task_id} must declare attach_output_dir"
        assert attach_inputs[0].required is True

        stage_positions = [_STAGE_ORDER[stage] for stage in task.stages]
        assert stage_positions == sorted(stage_positions), f"{task.task_id} stages must follow observe->verify order"
        assert len(stage_positions) == len(set(task.stages)), f"{task.task_id} stages must not repeat"

        if "act" not in task.stages:
            assert all(profile == "read_only" for profile in task.policy_by_stage.values()), (
                f"{task.task_id} has no act stage but still requests elevated policy"
            )

        assert task.evidence_requirements, f"{task.task_id} needs evidence requirements"
        assert task.acceptance_checks, f"{task.task_id} needs acceptance checks"
        assert task.fallback_playbooks, f"{task.task_id} needs fallback playbooks"

        required_ids = {spec.id for spec in task.required_inputs if spec.required}
        placeholder_ids = {
            match
            for template in task.canonical_request_templates
            for match in _PLACEHOLDER_RE.findall(template)
        }
        assert required_ids.issubset(placeholder_ids), f"{task.task_id} must reference all required inputs in templates"

        for spec in task.required_inputs:
            if spec.pattern:
                re.compile(spec.pattern)

        template_context = _SafeFormatDict(_template_context(task))
        for template in task.canonical_request_templates:
            rendered = template.format_map(template_context)
            unresolved = set(_PLACEHOLDER_RE.findall(rendered))
            assert not unresolved, (
                f"{task.task_id} leaves unresolved placeholders with required inputs only: {sorted(unresolved)}"
            )


def test_agent_mission_playbooks_parse_and_match_task_risk_contract():
    playbook_paths = sorted(PLAYBOOKS_DIR.glob("*.yaml"))
    assert playbook_paths, "expected playbook files"
    for playbook_path in playbook_paths:
        parse_playbook_yaml(playbook_path.read_text(encoding="utf-8"))

    for task_path in _task_paths():
        task = TaskDefinition.model_validate(_load_yaml(task_path))
        parsed_playbooks = _parsed_playbooks(task)

        saw_explicit_mutation = False
        saw_explicit_rollback = False

        for playbook_path, playbook in parsed_playbooks:
            actions = [step.action for step in playbook.steps]
            step_fault_types = [str(step.args.get("fault_type") or "") for step in playbook.steps if step.action == "inject_fault"]

            if any(action in _MUTATING_ACTIONS for action in actions):
                saw_explicit_mutation = True
            if "bgp_announce_prefix" in actions:
                assert "bgp_withdraw_prefix" in actions, f"{task.task_id} missing rollback withdraw in {playbook_path.name}"
                saw_explicit_rollback = True
            if any(fault_type and fault_type != "reset" for fault_type in step_fault_types):
                assert "reset" in step_fault_types, f"{task.task_id} missing fault reset in {playbook_path.name}"
                saw_explicit_rollback = True

        if task.rollback_required:
            assert saw_explicit_mutation, f"{task.task_id} requires rollback but fallback playbooks never mutate runtime"
            assert saw_explicit_rollback, f"{task.task_id} requires rollback but fallback playbooks never record rollback"
        else:
            assert not saw_explicit_mutation or "act" in task.stages, (
                f"{task.task_id} mutates runtime in fallback playbook without an act stage"
            )
