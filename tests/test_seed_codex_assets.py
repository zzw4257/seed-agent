from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_DIR = REPO_ROOT / "subrepos" / "seed-agent" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

from render_codex_seed_config import render_config
from seed_codex_assets import inspect_seed_codex, list_project_skill_ids, sync_project_skills


def test_project_codex_skills_exist_and_sync(tmp_path: Path):
    skill_ids = list_project_skill_ids()
    assert skill_ids == [
        "seed-attached-runtime",
        "seed-behavior-verification",
        "seed-task-runtime-loop",
    ]

    installed = sync_project_skills(tmp_path)
    assert installed == skill_ids
    for skill_id in skill_ids:
        skill_file = tmp_path / "skills" / skill_id / "SKILL.md"
        assert skill_file.exists()
        assert f'name: "{skill_id}"' in skill_file.read_text(encoding="utf-8")


def test_seed_codex_inspection_reports_active_surfaces(tmp_path: Path):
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

    summary = inspect_seed_codex(codex_home=tmp_path, config_path=config_path)

    assert summary["seed_codex"]["config_present"] is True
    assert summary["seed_codex"]["profile"] == "seed_codex_ops"
    assert summary["seed_codex"]["developer_instructions_present"] is True
    assert summary["mcp_servers"]["seedagent"]["enabled_tool_count"] >= 9
    assert summary["mcp_servers"]["seedops"]["enabled_tool_count"] >= 10
    assert summary["project_codex_skills"]["installed_skill_ids"] == list_project_skill_ids()
    assert summary["project_codex_skills"]["mentioned_in_developer_instructions"] == list_project_skill_ids()
    assert summary["project_plugins"]["active"] is False
    assert summary["legacy_internal_skills"]["auto_active_in_seed_codex_ui"] is False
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
    assert payload["project_codex_skills"]["installed_skill_ids"] == list_project_skill_ids()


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
    assert payload["project_codex_skills"]["installed_skill_ids"] == list_project_skill_ids()
