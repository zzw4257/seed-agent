import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import seedagent_mcp.planner_llm as planner_llm


def _valid_payload() -> str:
    return json.dumps(
        {
            "workspace": {
                "name": "lab1",
                "attach": {
                    "type": "compose",
                    "output_dir": "/tmp/output",
                    "label_prefix": "org.seedsecuritylabs.seedemu.meta.",
                },
            },
            "playbook_yaml": "version: 1\nname: demo\ndefaults:\n  selector: {}\nsteps:\n  - action: workspace_refresh\n    id: refresh\n",
            "follow_job": True,
            "download_artifacts": False,
            "artifacts_dir": "./seedops_artifacts",
            "notes": ["ok"],
        }
    )


def test_compile_llm_plan_valid_json(monkeypatch):
    monkeypatch.setattr(planner_llm, "get_completion", lambda _messages: _valid_payload())

    result = planner_llm.compile_llm_plan(
        request="summarize bgp",
        workspace_name="lab1",
        attach_output_dir=None,
        attach_name_regex=None,
        policy_profile="read_only",
        capabilities={"supported_actions": ["routing_bgp_summary"]},
    )

    assert result.workspace.name == "lab1"
    assert "workspace_refresh" in result.playbook_yaml


def test_compile_llm_plan_accepts_markdown_fenced_json(monkeypatch):
    monkeypatch.setattr(planner_llm, "get_completion", lambda _messages: f"```json\n{_valid_payload()}\n```")

    result = planner_llm.compile_llm_plan(
        request="summarize bgp",
        workspace_name="lab1",
        attach_output_dir=None,
        attach_name_regex=None,
        policy_profile="read_only",
        capabilities={},
    )
    assert result.playbook_yaml


def test_compile_llm_plan_invalid_json_raises(monkeypatch):
    monkeypatch.setattr(planner_llm, "get_completion", lambda _messages: "not-json")

    with pytest.raises(planner_llm.LlmPlannerError):
        planner_llm.compile_llm_plan(
            request="summarize bgp",
            workspace_name="lab1",
            attach_output_dir=None,
            attach_name_regex=None,
            policy_profile="read_only",
            capabilities={},
        )


def test_compile_llm_plan_accepts_yaml_mapping_when_json_parse_fails(monkeypatch):
    yaml_payload = """
workspace:
  name: lab1
  attach:
    type: compose
    output_dir: /tmp/output
    label_prefix: org.seedsecuritylabs.seedemu.meta.
playbook_yaml: |
  version: 1
  name: demo
  steps:
    - action: workspace_refresh
follow_job: true
download_artifacts: false
artifacts_dir: ./seedops_artifacts
notes:
  - yaml-ok
""".strip()
    monkeypatch.setattr(planner_llm, "get_completion", lambda _messages: yaml_payload)

    result = planner_llm.compile_llm_plan(
        request="summarize bgp",
        workspace_name="lab1",
        attach_output_dir=None,
        attach_name_regex=None,
        policy_profile="read_only",
        capabilities={},
    )

    assert result.workspace.name == "lab1"
    assert "workspace_refresh" in result.playbook_yaml


def test_compile_llm_plan_schema_validation_raises(monkeypatch):
    bad = json.dumps({"workspace": {"name": "lab1"}})
    monkeypatch.setattr(planner_llm, "get_completion", lambda _messages: bad)

    with pytest.raises(planner_llm.LlmPlannerError):
        planner_llm.compile_llm_plan(
            request="summarize bgp",
            workspace_name="lab1",
            attach_output_dir=None,
            attach_name_regex=None,
            policy_profile="read_only",
            capabilities={},
        )


def test_compile_llm_plan_prompt_uses_redacted_runtime_context(monkeypatch):
    captured = {}

    def _capture(messages):
        captured["messages"] = messages
        return _valid_payload()

    monkeypatch.setattr(planner_llm, "get_completion", _capture)

    planner_llm.compile_llm_plan(
        request="summarize routing state",
        workspace_name="lab1",
        attach_output_dir=None,
        attach_name_regex=None,
        policy_profile="read_only",
        capabilities={"supported_actions": ["routing_protocol_summary", "routing_looking_glass"]},
        runtime_context={
            "workspace_id": "ws1",
            "inventory_summary": {
                "total_nodes": 12,
                "asn_count": 4,
                "role_counts": {"Router": 6},
                "class_counts": {"Routing": 6},
                "scale_hint": "medium",
            },
        },
    )

    prompt = captured["messages"][0]["content"]
    assert "redacted" in prompt
    assert "routing_protocol_summary" in prompt
    assert "routing_looking_glass" in prompt
    assert "/tmp/output" not in prompt
    assert "sample_node_ids" not in prompt


def test_compile_llm_plan_explicit_attach_output_dir_overrides_invalid_model_attach(monkeypatch):
    bad_attach = json.dumps(
        {
            "workspace": {
                "name": "wrong-name",
                "attach": {
                    "type": "labels",
                    "output_dir": "/tmp/ignored",
                    "label_prefix": "org.seedsecuritylabs.seedemu.meta.",
                },
            },
            "playbook_yaml": "version: 1\nname: demo\nsteps:\n  - action: workspace_refresh\n",
            "follow_job": True,
            "download_artifacts": False,
            "artifacts_dir": "./seedops_artifacts",
            "notes": [],
        }
    )
    monkeypatch.setattr(planner_llm, "get_completion", lambda _messages: bad_attach)

    result = planner_llm.compile_llm_plan(
        request="summarize routing state",
        workspace_name="lab-explicit",
        attach_output_dir="/tmp/actual-output",
        attach_name_regex=None,
        policy_profile="read_only",
        capabilities={},
    )

    assert result.workspace.name == "lab-explicit"
    assert result.workspace.attach is not None
    assert result.workspace.attach.type == "compose"
    assert result.workspace.attach.output_dir == "/tmp/actual-output"


def test_compile_llm_plan_explicit_label_attach_overrides_invalid_model_attach(monkeypatch):
    bad_attach = json.dumps(
        {
            "workspace": {
                "name": "wrong-name",
                "attach": {
                    "type": "compose",
                    "output_dir": "/tmp/ignored",
                },
            },
            "playbook_yaml": "version: 1\nname: demo\nsteps:\n  - action: workspace_refresh\n",
            "follow_job": True,
            "download_artifacts": False,
            "artifacts_dir": "./seedops_artifacts",
            "notes": [],
        }
    )
    monkeypatch.setattr(planner_llm, "get_completion", lambda _messages: bad_attach)

    result = planner_llm.compile_llm_plan(
        request="summarize routing state",
        workspace_name="lab-labels",
        attach_output_dir=None,
        attach_name_regex="seed.*",
        policy_profile="read_only",
        capabilities={},
    )

    assert result.workspace.name == "lab-labels"
    assert result.workspace.attach is not None
    assert result.workspace.attach.type == "labels"
    assert result.workspace.attach.name_regex == "seed.*"
