#!/usr/bin/env python
"""Inspect and sync Seed-Codex project assets inside CODEX_HOME."""

from __future__ import annotations

import argparse
import json
import shutil
import tomllib
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
SEED_AGENT_DIR = SCRIPT_DIR.parent
REPO_ROOT = SEED_AGENT_DIR.parent.parent
PROJECT_CODEX_SKILLS_DIR = SEED_AGENT_DIR / "codex_skills"
LEGACY_INTERNAL_SKILLS_DIR = SEED_AGENT_DIR / "skills"
RENDER_SCRIPT = SCRIPT_DIR / "render_codex_seed_config.py"
ROOT_LAUNCHER = REPO_ROOT / "scripts" / "seed-codex"
SUBREPO_LAUNCHER = SCRIPT_DIR / "seed-codex"


def _skill_dirs(base_dir: Path) -> list[Path]:
    if not base_dir.exists():
        return []
    rows: list[Path] = []
    for path in sorted(base_dir.iterdir()):
        if path.is_dir() and (path / "SKILL.md").exists():
            rows.append(path)
    return rows


def list_project_skill_ids() -> list[str]:
    return [path.name for path in _skill_dirs(PROJECT_CODEX_SKILLS_DIR)]


def list_legacy_internal_skill_ids() -> list[str]:
    rows: list[str] = []
    if not LEGACY_INTERNAL_SKILLS_DIR.exists():
        return rows
    for level_dir in sorted(LEGACY_INTERNAL_SKILLS_DIR.iterdir()):
        if not level_dir.is_dir():
            continue
        for path in sorted(level_dir.glob("*.yaml")):
            rows.append(f"{level_dir.name}/{path.stem}")
    return rows


def sync_project_skills(codex_home: Path) -> list[str]:
    codex_home = Path(codex_home).expanduser().resolve()
    target_root = codex_home / "skills"
    target_root.mkdir(parents=True, exist_ok=True)

    installed: list[str] = []
    for source_dir in _skill_dirs(PROJECT_CODEX_SKILLS_DIR):
        target_dir = target_root / source_dir.name
        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(source_dir, target_dir)
        installed.append(source_dir.name)
    return installed


def _load_config(config_path: Path) -> dict:
    if not config_path.exists():
        return {}
    with config_path.open("rb") as handle:
        return tomllib.load(handle)


def _activation_chain(*, codex_home: Path, config_path: Path) -> list[dict]:
    return [
        {
            "step": "repo_root_launcher",
            "path": str(ROOT_LAUNCHER),
            "note": "Documented project entrypoint. Forwards to the subrepo shell wrapper.",
        },
        {
            "step": "subrepo_launcher",
            "path": str(SUBREPO_LAUNCHER),
            "note": "Real shell entrypoint for up/ui/inspect/probe-context/verify.",
        },
        {
            "step": "render_config",
            "path": str(RENDER_SCRIPT),
            "note": f"Writes {config_path} with developer instructions, model provider, MCP whitelist, and profile.",
        },
        {
            "step": "sync_project_skills",
            "path": str(SCRIPT_DIR / 'seed_codex_assets.py'),
            "note": f"Copies project Codex skills into {codex_home / 'skills'}.",
        },
        {
            "step": "codex_profile_launch",
            "profile": "seed_codex_ops",
            "codex_home": str(codex_home),
            "note": "Codex is launched with dedicated CODEX_HOME plus --profile seed_codex_ops, so the generated config and synced skills become active.",
        },
    ]


def _verification_surfaces() -> list[dict]:
    return [
        {
            "command": "scripts/seed-codex inspect",
            "purpose": "Prove the active prompt, MCP whitelist, project skill source, and plugin reality.",
        },
        {
            "command": "scripts/seed-codex probe-context",
            "purpose": "Verify attached-runtime environment awareness with Codex, provider, and MCP in the loop.",
        },
        {
            "command": "scripts/seed-codex verify",
            "purpose": "Run closed-loop policy, planning, run, and evidence regression checks.",
        },
    ]


def inspect_seed_codex(*, codex_home: Path, config_path: Path | None = None) -> dict:
    codex_home = Path(codex_home).expanduser().resolve()
    config_path = Path(config_path).expanduser().resolve() if config_path else codex_home / "config.toml"
    config = _load_config(config_path)

    project_skill_ids = list_project_skill_ids()
    installed_project_skills = [path.name for path in _skill_dirs(codex_home / "skills") if path.name in project_skill_ids]
    system_skill_ids = [path.name for path in _skill_dirs(codex_home / "skills" / ".system")]
    developer_instructions = str(config.get("developer_instructions") or "")
    mcp_servers = config.get("mcp_servers") or {}

    project_plugin_root = SEED_AGENT_DIR / "codex_plugins"
    project_plugin_ids: list[str] = []
    if project_plugin_root.exists():
        for path in sorted(project_plugin_root.iterdir()):
            if (path / ".codex-plugin" / "plugin.json").exists():
                project_plugin_ids.append(path.name)

    return {
        "seed_codex": {
            "repo_root": str(REPO_ROOT),
            "seed_agent_dir": str(SEED_AGENT_DIR),
            "repo_root_launcher": str(ROOT_LAUNCHER),
            "subrepo_launcher": str(SUBREPO_LAUNCHER),
            "codex_home": str(codex_home),
            "config_path": str(config_path),
            "config_present": config_path.exists(),
            "render_script": str(RENDER_SCRIPT),
            "profile": str(config.get("profile") or ""),
            "model_provider": str(config.get("model_provider") or ""),
            "model": str(config.get("model") or ""),
            "model_reasoning_effort": str(config.get("model_reasoning_effort") or ""),
            "developer_instructions_present": bool(developer_instructions.strip()),
            "developer_instructions_first_line": developer_instructions.strip().splitlines()[0] if developer_instructions.strip() else "",
        },
        "mcp_servers": {
            name: {
                "required": bool(server.get("required", False)),
                "url": str(server.get("url") or ""),
                "enabled_tools": list(server.get("enabled_tools") or []),
                "enabled_tool_count": len(list(server.get("enabled_tools") or [])),
            }
            for name, server in mcp_servers.items()
            if isinstance(server, dict)
        },
        "project_codex_skills": {
            "source_dir": str(PROJECT_CODEX_SKILLS_DIR),
            "skill_ids": project_skill_ids,
            "target_dir": str(codex_home / "skills"),
            "installed_skill_ids": installed_project_skills,
            "system_skill_count": len(system_skill_ids),
            "mentioned_in_developer_instructions": [
                skill_id for skill_id in project_skill_ids if skill_id in developer_instructions
            ],
        },
        "project_plugins": {
            "source_dir": str(project_plugin_root),
            "plugin_ids": project_plugin_ids,
            "active": bool(project_plugin_ids),
            "note": (
                "No project-local Codex plugin is shipped; CODEX_HOME/.tmp/plugins is only marketplace cache."
                if not project_plugin_ids
                else "Project-local Codex plugins are present."
            ),
        },
        "legacy_internal_skills": {
            "source_dir": str(LEGACY_INTERNAL_SKILLS_DIR),
            "skill_ids": list_legacy_internal_skill_ids(),
            "auto_active_in_seed_codex_ui": False,
            "note": "These YAML skills belong to the legacy BUILD-path agent graph, not the active seed-codex Codex skill surface.",
        },
        "codex_rules": {
            "rules_dir": str(codex_home / "rules"),
            "project_rule_source_dir": str(SEED_AGENT_DIR / "codex_rules"),
            "project_rule_ids": [],
        },
        "plugin_cache": {
            "cache_dir": str(codex_home / ".tmp" / "plugins"),
            "present": (codex_home / ".tmp" / "plugins").exists(),
            "active_project_surface": False,
        },
        "activation_chain": _activation_chain(codex_home=codex_home, config_path=config_path),
        "verification_surfaces": _verification_surfaces(),
    }


def render_inspection_markdown(summary: dict) -> str:
    seed_codex = summary["seed_codex"]
    project_skills = summary["project_codex_skills"]
    project_plugins = summary["project_plugins"]
    legacy_skills = summary["legacy_internal_skills"]
    mcp_servers = summary["mcp_servers"]
    activation_chain = summary["activation_chain"]
    verification_surfaces = summary["verification_surfaces"]

    lines = [
        "# Seed-Codex Active Stack",
        "",
        "## Active Surfaces",
        f"- repo-root launcher: `{seed_codex['repo_root_launcher']}`",
        f"- subrepo launcher: `{seed_codex['subrepo_launcher']}`",
        f"- CODEX_HOME: `{seed_codex['codex_home']}`",
        f"- config.toml: `{seed_codex['config_path']}`",
        f"- system prompt source: `{seed_codex['render_script']}`",
        f"- active profile: `{seed_codex['profile']}`",
        f"- active model: `{seed_codex['model_provider']}:{seed_codex['model']}`",
        "",
        "## MCP Surface",
    ]

    for name in sorted(mcp_servers):
        server = mcp_servers[name]
        lines.append(
            f"- `{name}`: required={str(server['required']).lower()} tools={server['enabled_tool_count']} url={server['url']}"
        )

    lines.extend(
        [
            "",
            "## Project Codex Skills",
            f"- source dir: `{project_skills['source_dir']}`",
            f"- installed dir: `{project_skills['target_dir']}`",
            f"- project skills: `{', '.join(project_skills['skill_ids']) or 'none'}`",
            f"- installed skills: `{', '.join(project_skills['installed_skill_ids']) or 'none'}`",
            "",
            "## Project Plugin Status",
            f"- plugin source dir: `{project_plugins['source_dir']}`",
            f"- active project plugins: `{', '.join(project_plugins['plugin_ids']) or 'none'}`",
            f"- note: {project_plugins['note']}",
            "",
            "## Legacy Internal Skill System",
            f"- source dir: `{legacy_skills['source_dir']}`",
            f"- legacy skill ids: `{', '.join(legacy_skills['skill_ids']) or 'none'}`",
            f"- auto-active in `seed-codex ui`: `{str(legacy_skills['auto_active_in_seed_codex_ui']).lower()}`",
            f"- note: {legacy_skills['note']}",
        ]
    )

    lines.extend(
        [
            "",
            "## Activation Chain",
        ]
    )
    for row in activation_chain:
        details: list[str] = []
        if row.get("path"):
            details.append(f"path=`{row['path']}`")
        if row.get("profile"):
            details.append(f"profile=`{row['profile']}`")
        if row.get("codex_home"):
            details.append(f"codex_home=`{row['codex_home']}`")
        suffix = f" ({', '.join(details)})" if details else ""
        lines.append(f"- `{row['step']}`{suffix}: {row['note']}")

    lines.extend(
        [
            "",
            "## Verification Surfaces",
        ]
    )
    for row in verification_surfaces:
        lines.append(f"- `{row['command']}`: {row['purpose']}")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed-Codex CODEX_HOME asset management")
    sub = parser.add_subparsers(dest="command", required=True)

    sync_parser = sub.add_parser("sync", help="Sync project Codex skills into CODEX_HOME")
    sync_parser.add_argument("--codex-home", required=True)

    inspect_parser = sub.add_parser("inspect", help="Inspect active Seed-Codex stack")
    inspect_parser.add_argument("--codex-home", required=True)
    inspect_parser.add_argument("--config", default="")
    inspect_parser.add_argument("--format", choices=["json", "markdown"], default="markdown")
    inspect_parser.add_argument("--out", default="")

    args = parser.parse_args()

    if args.command == "sync":
        installed = sync_project_skills(Path(args.codex_home))
        print(json.dumps({"codex_home": str(Path(args.codex_home).expanduser().resolve()), "installed_skill_ids": installed}, indent=2))
        return 0

    config_path = Path(args.config).expanduser().resolve() if str(args.config).strip() else None
    summary = inspect_seed_codex(codex_home=Path(args.codex_home), config_path=config_path)

    if args.format == "json":
        rendered = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    else:
        rendered = render_inspection_markdown(summary)

    if str(args.out).strip():
        out_path = Path(args.out).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")

    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
