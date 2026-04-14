from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
from urllib import request as urllib_request
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_DIR = REPO_ROOT / "subrepos" / "seed-agent" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

from render_codex_seed_config import render_config
from seed_codex_assets import inspect_seed_codex, list_project_skill_ids, sync_project_skills


def test_project_codex_skills_exist_and_sync(tmp_path: Path):
    skill_ids = list_project_skill_ids()
    assert skill_ids == [
        "seed-behavior-verification",
        "seed-bgp-control-plane",
        "seed-bgp-looking-glass",
        "seed-exabgp-tool",
        "seed-runtime-operator",
        "seed-task-runtime-loop",
    ]

    installed = sync_project_skills(tmp_path)
    assert installed == skill_ids
    for skill_id in skill_ids:
        skill_file = tmp_path / "skills" / skill_id / "SKILL.md"
        assert skill_file.exists()
        assert f'name: "{skill_id}"' in skill_file.read_text(encoding="utf-8")
        agent_yaml = tmp_path / "skills" / skill_id / "agents" / "openai.yaml"
        assert agent_yaml.exists()

    assert (tmp_path / "skills" / "seed-runtime-operator" / "references" / "runtime-rules.md").exists()
    assert (tmp_path / "skills" / "seed-bgp-control-plane" / "references" / "backend-evidence.md").exists()
    assert (tmp_path / "skills" / "seed-exabgp-tool" / "references" / "discovery-checklist.md").exists()
    assert (tmp_path / "skills" / "seed-bgp-looking-glass" / "references" / "continuous-checks.md").exists()
    assert (tmp_path / "skills" / "seed-task-runtime-loop" / "references" / "task-contract.md").exists()
    assert (tmp_path / "skills" / "seed-behavior-verification" / "references" / "verification-checklist.md").exists()


def test_sync_project_skills_removes_stale_managed_skill_dirs(tmp_path: Path):
    target_root = tmp_path / "skills"
    stale_dir = target_root / "seed-attached-runtime"
    stale_dir.mkdir(parents=True, exist_ok=True)
    (stale_dir / "SKILL.md").write_text("stale", encoding="utf-8")
    (target_root / ".seed-codex-managed-skills.json").write_text(
        json.dumps({"project_skill_ids": ["seed-attached-runtime"]}, ensure_ascii=False),
        encoding="utf-8",
    )

    installed = sync_project_skills(tmp_path)

    assert "seed-runtime-operator" in installed
    assert not stale_dir.exists()


def test_seed_codex_inspection_reports_active_surfaces(tmp_path: Path, monkeypatch):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        render_config(
            seedagent_url="http://127.0.0.1:8100/mcp",
            seedops_url="http://127.0.0.1:8000/mcp",
            seedagent_required=True,
            seedops_required=False,
        ),
        encoding="utf-8",
    )
    sync_project_skills(tmp_path)
    monkeypatch.setenv("SEED_CODEX_ACTIVE_RUNTIMES_JSON", "[]")

    summary = inspect_seed_codex(codex_home=tmp_path, config_path=config_path)

    assert summary["seed_codex"]["config_present"] is True
    assert summary["seed_codex"]["profile"] == "seed_codex_ops"
    assert summary["seed_codex"]["model"] == "gpt-5.4"
    assert summary["seed_codex"]["model_reasoning_effort"] == "low"
    assert summary["seed_codex"]["intended_identity"] == "anonymous_runtime_operator"
    assert summary["seed_codex"]["attach_is_bootstrap_hint"] is True
    assert summary["seed_codex"]["baseline_dir_is_identity"] is False
    assert summary["seed_codex"]["container_shell_is_primary"] is False
    assert summary["seed_codex"]["single_active_runtime_autobind"] is True
    assert summary["seed_codex"]["developer_instructions_present"] is True
    assert summary["mcp_servers"]["seedagent"]["enabled_tool_count"] >= 9
    assert summary["mcp_servers"]["seedops"]["enabled_tool_count"] >= 10
    assert "workspace_refresh" in summary["mcp_servers"]["seedops"]["enabled_tools"]
    assert "routing_protocol_summary" in summary["mcp_servers"]["seedops"]["enabled_tools"]
    assert "routing_looking_glass" in summary["mcp_servers"]["seedops"]["enabled_tools"]
    assert summary["project_codex_skills"]["installed_skill_ids"] == list_project_skill_ids()
    assert summary["project_codex_skills"]["mentioned_in_developer_instructions"] == list_project_skill_ids()
    assert summary["project_plugins"]["active"] is False
    assert summary["legacy_internal_skills"]["auto_active_in_seed_codex_ui"] is False
    assert any(row["command"] == "ui" and row["primary_role"] == "interactive_runtime_operator" for row in summary["command_surfaces"])
    assert any(row["command"] == "mission" and row["primary_role"] == "structured_task_contract" for row in summary["command_surfaces"])
    assert any(row["skill"] == "seed-runtime-operator" for row in summary["skill_surfaces"])
    assert any(row["skill"] == "seed-exabgp-tool" for row in summary["skill_surfaces"])
    assert any(row["skill"] == "seed-bgp-looking-glass" for row in summary["skill_surfaces"])
    assert summary["active_runtimes"] == []
    assert summary["activation_chain"][0]["step"] == "repo_root_launcher"
    assert summary["verification_surfaces"][0]["command"] == "scripts/seed-codex inspect"


def test_seed_codex_assets_cli_inspect_json(tmp_path: Path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        render_config(
            seedagent_url="http://127.0.0.1:8100/mcp",
            seedops_url="http://127.0.0.1:8000/mcp",
            seedagent_required=True,
            seedops_required=False,
        ),
        encoding="utf-8",
    )
    sync_project_skills(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_DIR / "seed_codex_assets.py"),
            "inspect",
            "--codex-home",
            str(tmp_path),
            "--config",
            str(config_path),
            "--format",
            "json",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["seed_codex"]["profile"] == "seed_codex_ops"
    assert payload["seed_codex"]["model"] == "gpt-5.4"
    assert payload["seed_codex"]["intended_identity"] == "anonymous_runtime_operator"
    assert payload["project_codex_skills"]["installed_skill_ids"] == list_project_skill_ids()


def test_seed_codex_assets_cli_inspect_html(tmp_path: Path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        render_config(
            seedagent_url="http://127.0.0.1:8100/mcp",
            seedops_url="http://127.0.0.1:8000/mcp",
            seedagent_required=True,
            seedops_required=False,
        ),
        encoding="utf-8",
    )
    sync_project_skills(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_DIR / "seed_codex_assets.py"),
            "inspect",
            "--codex-home",
            str(tmp_path),
            "--config",
            str(config_path),
            "--format",
            "html",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "<title>Seed-Codex Inspect Dashboard</title>" in result.stdout
    assert "anonymous_runtime_operator" in result.stdout
    assert "Attach is bootstrap hint" in result.stdout
    assert "Command Semantics" in result.stdout
    assert "Skill Semantics" in result.stdout


def test_seed_codex_inspection_reports_active_runtime_override(tmp_path: Path, monkeypatch):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        render_config(
            seedagent_url="http://127.0.0.1:8100/mcp",
            seedops_url="http://127.0.0.1:8000/mcp",
            seedagent_required=True,
            seedops_required=False,
        ),
        encoding="utf-8",
    )
    sync_project_skills(tmp_path)
    monkeypatch.setenv(
        "SEED_CODEX_ACTIVE_RUNTIMES_JSON",
        json.dumps(
            [
                {
                    "bundle": "Z14",
                    "source": "A14_bgp_event_looking_glass",
                    "output_dir": "/tmp/a14/output",
                    "service_count": 6,
                    "container_names": ["lg", "viewer"],
                }
            ]
        ),
    )

    summary = inspect_seed_codex(codex_home=tmp_path, config_path=config_path)
    assert summary["active_runtimes"][0]["bundle"] == "Z14"
    assert summary["active_runtimes"][0]["service_count"] == 6


def test_repo_root_seed_codex_wrapper_inspect_json(tmp_path: Path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        render_config(
            seedagent_url="http://127.0.0.1:8100/mcp",
            seedops_url="http://127.0.0.1:8000/mcp",
            seedagent_required=True,
            seedops_required=False,
        ),
        encoding="utf-8",
    )
    sync_project_skills(tmp_path)

    env = os.environ.copy()
    env["CODEX_HOME"] = str(tmp_path)

    result = subprocess.run(
        [
            str(REPO_ROOT / "scripts" / "seed-codex"),
            "inspect",
            "--format",
            "json",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["seed_codex"]["codex_home"] == str(tmp_path.resolve())
    assert payload["seed_codex"]["repo_root_launcher"] == str((REPO_ROOT / "scripts" / "seed-codex").resolve())
    assert payload["seed_codex"]["model_reasoning_effort"] == "low"
    assert payload["seed_codex"]["attach_is_bootstrap_hint"] is True
    assert payload["project_codex_skills"]["installed_skill_ids"] == list_project_skill_ids()


def test_repo_root_seed_codex_wrapper_inspect_dashboard(tmp_path: Path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        render_config(
            seedagent_url="http://127.0.0.1:8100/mcp",
            seedops_url="http://127.0.0.1:8000/mcp",
            seedagent_required=True,
            seedops_required=False,
        ),
        encoding="utf-8",
    )
    sync_project_skills(tmp_path)
    out_path = tmp_path / "inspect-dashboard.html"

    env = os.environ.copy()
    env["CODEX_HOME"] = str(tmp_path)
    env["SEED_CODEX_ACTIVE_RUNTIMES_JSON"] = json.dumps(
        [
            {
                "bundle": "Z12",
                "source": "A12_bgp_mixed_backend",
                "output_dir": "/tmp/a12/output",
                "service_count": 9,
                "container_names": ["r1", "r2"],
            }
        ]
    )

    result = subprocess.run(
        [
            str(REPO_ROOT / "scripts" / "seed-codex"),
            "inspect-dashboard",
            "--out",
            str(out_path),
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert out_path.exists()
    html = out_path.read_text(encoding="utf-8")
    assert "Seed-Codex Inspect Dashboard" in html
    assert "anonymous_runtime_operator" in html
    assert "interactive_runtime_operator" in html
    assert "Active Runtimes" in html
    assert "A12_bgp_mixed_backend" in html


def test_repo_root_seed_codex_wrapper_inspect_dashboard_serve(tmp_path: Path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        render_config(
            seedagent_url="http://127.0.0.1:8100/mcp",
            seedops_url="http://127.0.0.1:8000/mcp",
            seedagent_required=True,
            seedops_required=False,
        ),
        encoding="utf-8",
    )
    sync_project_skills(tmp_path)
    out_path = tmp_path / "inspect-dashboard.html"
    log_dir = tmp_path / "logs"

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    env = os.environ.copy()
    env["CODEX_HOME"] = str(tmp_path)
    env["SEED_BOOTSTRAP_LOG_DIR"] = str(log_dir)

    result = subprocess.run(
        [
            str(REPO_ROOT / "scripts" / "seed-codex"),
            "inspect-dashboard",
            "--out",
            str(out_path),
            "--serve",
            "--port",
            str(port),
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    try:
        assert result.returncode == 0, result.stderr
        assert f"http://127.0.0.1:{port}/{out_path.name}" in result.stdout
        body = urllib_request.urlopen(f"http://127.0.0.1:{port}/{out_path.name}", timeout=3).read().decode("utf-8")
        assert "Seed-Codex Inspect Dashboard" in body
    finally:
        pid_file = log_dir / "inspect-dashboard.pid"
        if pid_file.exists():
            try:
                os.kill(int(pid_file.read_text(encoding="utf-8").strip()), signal.SIGTERM)
            except Exception:
                pass
