#!/usr/bin/env python
"""Inspect and sync Seed-Codex project assets inside CODEX_HOME."""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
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
MANAGED_SKILLS_MANIFEST = ".seed-codex-managed-skills.json"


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
    manifest_path = target_root / MANAGED_SKILLS_MANIFEST

    previous_ids: list[str] = []
    if manifest_path.exists():
        try:
            previous_ids = list(json.loads(manifest_path.read_text(encoding="utf-8")).get("project_skill_ids") or [])
        except Exception:
            previous_ids = []

    installed: list[str] = []
    source_dirs = _skill_dirs(PROJECT_CODEX_SKILLS_DIR)
    current_ids = [path.name for path in source_dirs]

    for stale_id in previous_ids:
        if stale_id in current_ids:
            continue
        stale_dir = target_root / stale_id
        if stale_dir.exists():
            shutil.rmtree(stale_dir)

    for path in sorted(target_root.iterdir()):
        if not path.is_dir():
            continue
        if path.name == ".system":
            continue
        if path.name in current_ids:
            continue
        if not path.name.startswith("seed-"):
            continue
        if not (path / "SKILL.md").exists():
            continue
        shutil.rmtree(path)

    for source_dir in source_dirs:
        target_dir = target_root / source_dir.name
        if target_dir.exists():
            shutil.rmtree(target_dir)
        shutil.copytree(source_dir, target_dir)
        installed.append(source_dir.name)
    manifest_path.write_text(json.dumps({"project_skill_ids": installed}, indent=2, ensure_ascii=False), encoding="utf-8")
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


def _manifest_runtime_map() -> dict[str, dict[str, str]]:
    manifest = REPO_ROOT / "examples" / "agent-specific" / "manifest.yaml"
    if not manifest.exists():
        return {}
    try:
        import yaml

        data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    mapping: dict[str, dict[str, str]] = {}
    for row in data.get("bundles") or []:
        if not isinstance(row, dict):
            continue
        output_dir = row.get("output_dir")
        if not output_dir:
            continue
        abs_output = str((REPO_ROOT / str(output_dir)).resolve())
        mapping[abs_output] = {
            "bundle": str(row.get("id") or ""),
            "slug": str(row.get("slug") or ""),
            "source": str(row.get("source_example") or ""),
            "title": str(row.get("title") or ""),
        }
    return mapping


def _active_runtimes() -> list[dict[str, object]]:
    override = (os.environ.get("SEED_CODEX_ACTIVE_RUNTIMES_JSON") or "").strip()
    if override:
        try:
            rows = json.loads(override)
        except Exception:
            rows = []
        return list(rows) if isinstance(rows, list) else []

    if shutil.which("docker") is None:
        return []

    result = subprocess.run(
        [
            "docker",
            "ps",
            "--format",
            "{{.Names}}|{{.Label \"com.docker.compose.project.working_dir\"}}",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []

    grouped: dict[str, list[str]] = {}
    for line in result.stdout.splitlines():
        if "|" not in line:
            continue
        name, workdir = line.split("|", 1)
        runtime_dir = str(Path(workdir.strip()).resolve()) if workdir.strip() else ""
        if not runtime_dir or not runtime_dir.startswith(str(REPO_ROOT)):
            continue
        if "/examples/" not in runtime_dir:
            continue
        grouped.setdefault(runtime_dir, []).append(name.strip())

    manifest_map = _manifest_runtime_map()
    rows: list[dict[str, object]] = []
    for runtime_dir in sorted(grouped):
        meta = manifest_map.get(runtime_dir, {})
        rows.append(
            {
                "output_dir": runtime_dir,
                "service_count": len(grouped[runtime_dir]),
                "bundle": str(meta.get("bundle") or ""),
                "slug": str(meta.get("slug") or ""),
                "source": str(meta.get("source") or ""),
                "title": str(meta.get("title") or Path(runtime_dir).name),
                "container_names": list(grouped[runtime_dir]),
            }
        )
    return rows


def _command_surfaces() -> list[dict]:
    return [
        {
            "command": "ui",
            "primary_role": "interactive_runtime_operator",
            "when_to_use": "default human-facing entrypoint for live work on the current runtime",
            "not_for": "deterministic replay or contract testing",
        },
        {
            "command": "chat",
            "primary_role": "ui_alias",
            "when_to_use": "same as ui; convenience alias only",
            "not_for": "separate semantics from ui",
        },
        {
            "command": "plan",
            "primary_role": "high_level_plan_surface",
            "when_to_use": "show the planned high-level path without executing",
            "not_for": "final proof of runtime behavior",
        },
        {
            "command": "run",
            "primary_role": "one_shot_execution_surface",
            "when_to_use": "single-shot attached-runtime execution without opening a task contract",
            "not_for": "approval-heavy or repeatable mission workflows",
        },
        {
            "command": "mission",
            "primary_role": "structured_task_contract",
            "when_to_use": "begin/reply/execute/status flows with gates, rollback, and auditability",
            "not_for": "casual interactive exploration",
        },
        {
            "command": "probe-context",
            "primary_role": "model_in_the_loop_runtime_awareness_probe",
            "when_to_use": "prove that Codex + MCP can understand the active runtime before a demo",
            "not_for": "full task execution",
        },
        {
            "command": "verify",
            "primary_role": "closed_loop_regression_check",
            "when_to_use": "policy/plan/run/evidence regression checks",
            "not_for": "main demo interaction",
        },
        {
            "command": "inspect",
            "primary_role": "stack_fact_dump",
            "when_to_use": "read active prompt, skills, MCP whitelist, and harness identity",
            "not_for": "runtime diagnosis",
        },
        {
            "command": "inspect-dashboard",
            "primary_role": "inspect_visualization",
            "when_to_use": "visualize inspect facts as adjustable vs read-only surfaces",
            "not_for": "runtime control or diagnosis",
        },
        {
            "command": "status",
            "primary_role": "service_and_runtime_snapshot",
            "when_to_use": "check MCP liveness and active runtime summary quickly",
            "not_for": "detailed harness introspection",
        },
        {
            "command": "context",
            "primary_role": "runtime_context_snapshot",
            "when_to_use": "see discovered active compose targets and next-step hints",
            "not_for": "full stack configuration analysis",
        },
        {
            "command": "experiment-table",
            "primary_role": "manual_demo_matrix",
            "when_to_use": "render baseline/showcase matrix for human demo prep",
            "not_for": "live runtime operations",
        },
        {
            "command": "audit-runtime",
            "primary_role": "source_backed_tool_audit",
            "when_to_use": "inspect the repo-backed tool/API surface",
            "not_for": "live task execution",
        },
    ]


def _skill_surfaces() -> list[dict]:
    return [
        {
            "skill": "seed-runtime-operator",
            "primary_role": "default identity layer for anonymous runtime takeover",
            "not_for": "deep BGP semantics or contract gating by itself",
        },
        {
            "skill": "seed-bgp-control-plane",
            "primary_role": "BIRD/FRR/ExaBGP/looking-glass control-plane reasoning",
            "not_for": "generic service debugging outside control-plane context",
        },
        {
            "skill": "seed-exabgp-tool",
            "primary_role": "ExaBGP tool-node discovery, evidence confirmation, and reuse planning",
            "not_for": "acting as the default skill for every generic BGP issue",
        },
        {
            "skill": "seed-bgp-looking-glass",
            "primary_role": "route-state versus event-view explanation and continuous observability checks",
            "not_for": "generic routing mutation or non-observability tasks",
        },
        {
            "skill": "seed-task-runtime-loop",
            "primary_role": "structured mission begin/reply/execute/status loop",
            "not_for": "free-form one-shot chat by default",
        },
        {
            "skill": "seed-behavior-verification",
            "primary_role": "prove attach, planner path, fallback status, and evidence quality",
            "not_for": "being the main operational identity during a normal task",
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
            "intended_identity": "anonymous_runtime_operator",
            "task_focus": [
                "service_reachability",
                "path_failure",
                "peer_instability",
                "page_or_dashboard_behavior",
                "control_plane_state",
            ],
            "attach_is_bootstrap_hint": True,
            "baseline_dir_is_identity": False,
            "container_shell_is_primary": False,
            "single_active_runtime_autobind": True,
            "ui_workspace_is_implicit": True,
            "ui_should_not_request_setup_checklist_by_default": True,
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
        "command_surfaces": _command_surfaces(),
        "skill_surfaces": _skill_surfaces(),
        "active_runtimes": _active_runtimes(),
        "verification_surfaces": _verification_surfaces(),
    }


def render_inspection_markdown(summary: dict) -> str:
    seed_codex = summary["seed_codex"]
    project_skills = summary["project_codex_skills"]
    project_plugins = summary["project_plugins"]
    legacy_skills = summary["legacy_internal_skills"]
    mcp_servers = summary["mcp_servers"]
    activation_chain = summary["activation_chain"]
    command_surfaces = summary["command_surfaces"]
    skill_surfaces = summary["skill_surfaces"]
    active_runtimes = summary["active_runtimes"]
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
        f"- intended identity: `{seed_codex['intended_identity']}`",
        f"- attach is bootstrap hint: `{str(seed_codex['attach_is_bootstrap_hint']).lower()}`",
        f"- baseline dir is identity: `{str(seed_codex['baseline_dir_is_identity']).lower()}`",
        f"- container shell is primary: `{str(seed_codex['container_shell_is_primary']).lower()}`",
        f"- single active runtime autobind: `{str(seed_codex['single_active_runtime_autobind']).lower()}`",
        f"- ui workspace is implicit: `{str(seed_codex['ui_workspace_is_implicit']).lower()}`",
        f"- ui setup checklist by default: `{str(seed_codex['ui_should_not_request_setup_checklist_by_default']).lower()}`",
        f"- task focus: `{', '.join(seed_codex['task_focus'])}`",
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
            "## Command Semantics",
        ]
    )
    for row in command_surfaces:
        lines.append(
            f"- `{row['command']}`: role=`{row['primary_role']}` | use=`{row['when_to_use']}` | not-for=`{row['not_for']}`"
        )

    lines.extend(
        [
            "",
            "## Skill Semantics",
        ]
    )
    for row in skill_surfaces:
        lines.append(
            f"- `{row['skill']}`: role=`{row['primary_role']}` | not-for=`{row['not_for']}`"
        )

    lines.extend(
        [
            "",
            "## Active Runtimes",
        ]
    )
    if active_runtimes:
        for row in active_runtimes:
            lines.append(
                f"- bundle=`{row.get('bundle') or 'unknown'}` source=`{row.get('source') or 'unknown'}` services={row.get('service_count')} output=`{row.get('output_dir')}`"
            )
    else:
        lines.append("- none detected")

    lines.extend(
        [
            "",
            "## Verification Surfaces",
        ]
    )
    for row in verification_surfaces:
        lines.append(f"- `{row['command']}`: {row['purpose']}")

    return "\n".join(lines) + "\n"


def _html_join_items(items: list[str]) -> str:
    if not items:
        return "<span class='muted'>none</span>"
    return "".join(f"<li><code>{html.escape(item)}</code></li>" for item in items)


def _html_table(rows: list[tuple[str, str, str]]) -> str:
    body = "".join(
        "<tr>"
        f"<th>{html.escape(label)}</th>"
        f"<td>{value}</td>"
        f"<td>{html.escape(note)}</td>"
        "</tr>"
        for label, value, note in rows
    )
    return (
        "<table class='facts'>"
        "<thead><tr><th>Field</th><th>Value</th><th>Meaning</th></tr></thead>"
        f"<tbody>{body}</tbody>"
        "</table>"
    )


def render_inspection_html(summary: dict) -> str:
    seed_codex = summary["seed_codex"]
    mcp_servers = summary["mcp_servers"]
    project_skills = summary["project_codex_skills"]
    project_plugins = summary["project_plugins"]
    legacy_skills = summary["legacy_internal_skills"]
    activation_chain = summary["activation_chain"]
    verification_surfaces = summary["verification_surfaces"]
    command_surfaces = summary["command_surfaces"]
    skill_surfaces = summary["skill_surfaces"]
    active_runtimes = summary["active_runtimes"]

    adjustable_rows = [
        ("CODEX_HOME", f"<code>{html.escape(seed_codex['codex_home'])}</code>", "Project-scoped Codex home; repo-local state lives here."),
        ("Profile", f"<code>{html.escape(seed_codex['profile'])}</code>", "Active Codex profile selected by seed-codex."),
        ("Model", f"<code>{html.escape(seed_codex['model_provider'])}:{html.escape(seed_codex['model'])}</code>", "Current model provider and model id."),
        ("Reasoning effort", f"<code>{html.escape(seed_codex['model_reasoning_effort'])}</code>", "Default effort configured for the active profile."),
        (
            "SeedAgent MCP",
            f"<code>{html.escape(mcp_servers['seedagent']['url'])}</code> "
            f"<span class='pill'>{mcp_servers['seedagent']['enabled_tool_count']} tools</span>",
            "Primary high-level runtime surface.",
        ),
        (
            "SeedOps MCP",
            f"<code>{html.escape(mcp_servers['seedops']['url'])}</code> "
            f"<span class='pill'>{mcp_servers['seedops']['enabled_tool_count']} tools</span>",
            "Bounded support surface for read-only runtime evidence.",
        ),
        (
            "Project skills",
            f"<ul>{_html_join_items(list(project_skills['installed_skill_ids']))}</ul>",
            "Repo-shipped Codex skills synced into CODEX_HOME.",
        ),
    ]

    readonly_rows = [
        ("Intended identity", f"<code>{html.escape(seed_codex['intended_identity'])}</code>", "This harness is positioned as an anonymous runtime operator."),
        (
            "Attach is bootstrap hint",
            f"<code>{str(seed_codex['attach_is_bootstrap_hint']).lower()}</code>",
            "Attach paths help enter the runtime; they are not the task identity.",
        ),
        (
            "Baseline dir is identity",
            f"<code>{str(seed_codex['baseline_dir_is_identity']).lower()}</code>",
            "The harness should not define itself by example/output directory names.",
        ),
        (
            "Container shell is primary",
            f"<code>{str(seed_codex['container_shell_is_primary']).lower()}</code>",
            "Container shell is a fallback aid, not the default analysis path.",
        ),
        (
            "Single runtime autobind",
            f"<code>{str(seed_codex['single_active_runtime_autobind']).lower()}</code>",
            "When only one live runtime exists, seed-codex intends to bind the default workspace to it.",
        ),
        (
            "UI workspace is implicit",
            f"<code>{str(seed_codex['ui_workspace_is_implicit']).lower()}</code>",
            "In normal chat, workspace naming should stay implicit unless the user is switching runtimes.",
        ),
        (
            "UI setup checklist by default",
            f"<code>{str(seed_codex['ui_should_not_request_setup_checklist_by_default']).lower()}</code>",
            "Normal UI dialogue should not fall back to generic setup checklists when a current runtime exists.",
        ),
        (
            "Project plugins",
            f"<code>{'present' if project_plugins['active'] else 'none'}</code>",
            "No project plugin layer is active today.",
        ),
        (
            "Legacy YAML skills auto-active",
            f"<code>{str(legacy_skills['auto_active_in_seed_codex_ui']).lower()}</code>",
            "Legacy BUILD-path YAML skills are not part of seed-codex ui.",
        ),
    ]

    mcp_cards = "".join(
        "<section class='card'>"
        f"<h3>{html.escape(name)}</h3>"
        f"<p><code>{html.escape(str(server['url']))}</code></p>"
        f"<p class='meta'>required={str(server['required']).lower()} | tools={server['enabled_tool_count']}</p>"
        f"<details><summary>enabled tools</summary><ul>{_html_join_items(list(server['enabled_tools']))}</ul></details>"
        "</section>"
        for name, server in sorted(mcp_servers.items())
    )

    skill_cards = "".join(
        "<section class='card'>"
        f"<h3>{html.escape(skill_id)}</h3>"
        f"<p class='meta'>source: <code>{html.escape(str(project_skills['source_dir']))}</code></p>"
        "</section>"
        for skill_id in project_skills["installed_skill_ids"]
    )
    active_runtime_cards = "".join(
        "<section class='card'>"
        f"<h3>{html.escape(str(row.get('bundle') or 'unknown'))}: {html.escape(str(row.get('source') or row.get('title') or 'runtime'))}</h3>"
        f"<p><code>{html.escape(str(row.get('output_dir') or ''))}</code></p>"
        f"<p class='meta'>services={html.escape(str(row.get('service_count') or 0))}</p>"
        f"<details><summary>containers</summary><ul>{_html_join_items([str(name) for name in row.get('container_names') or []])}</ul></details>"
        "</section>"
        for row in active_runtimes
    ) or "<section class='card'><h3>No active runtime</h3><p class='meta'>No running compose-backed SEED examples detected.</p></section>"

    chain_rows = "".join(
        "<li>"
        f"<strong>{html.escape(row['step'])}</strong>: {html.escape(row['note'])}"
        "</li>"
        for row in activation_chain
    )
    verify_rows = "".join(
        "<li>"
        f"<code>{html.escape(row['command'])}</code>: {html.escape(row['purpose'])}"
        "</li>"
        for row in verification_surfaces
    )
    command_rows = "".join(
        "<tr>"
        f"<th><code>{html.escape(row['command'])}</code></th>"
        f"<td>{html.escape(row['primary_role'])}</td>"
        f"<td>{html.escape(row['when_to_use'])}</td>"
        f"<td>{html.escape(row['not_for'])}</td>"
        "</tr>"
        for row in command_surfaces
    )
    skill_rows = "".join(
        "<tr>"
        f"<th><code>{html.escape(row['skill'])}</code></th>"
        f"<td>{html.escape(row['primary_role'])}</td>"
        f"<td>{html.escape(row['not_for'])}</td>"
        "</tr>"
        for row in skill_surfaces
    )

    raw_json = html.escape(json.dumps(summary, indent=2, ensure_ascii=False))

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Seed-Codex Inspect Dashboard</title>
  <style>
    :root {{
      --bg: #f4f1ea;
      --panel: #fffdf8;
      --ink: #1f2933;
      --muted: #5f6c76;
      --line: #d9d1c5;
      --accent: #8c3b2a;
      --accent-soft: #f5ddd6;
      --pill: #e7eef8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
      color: var(--ink);
      background:
        radial-gradient(circle at top left, #fff8ef 0, transparent 28rem),
        linear-gradient(180deg, #f7f3ec 0%, var(--bg) 100%);
    }}
    header {{
      padding: 2rem 2.2rem 1rem;
      border-bottom: 1px solid var(--line);
      background: rgba(255, 253, 248, 0.86);
      backdrop-filter: blur(8px);
      position: sticky;
      top: 0;
      z-index: 10;
    }}
    h1, h2, h3 {{ margin: 0; }}
    h1 {{ font-size: 1.8rem; }}
    h2 {{ font-size: 1.1rem; margin-bottom: 0.8rem; }}
    h3 {{ font-size: 1rem; margin-bottom: 0.4rem; }}
    p {{ margin: 0.2rem 0; line-height: 1.5; }}
    main {{
      padding: 1.4rem 2.2rem 2rem;
      display: grid;
      gap: 1rem;
    }}
    .grid {{
      display: grid;
      gap: 1rem;
      grid-template-columns: repeat(auto-fit, minmax(18rem, 1fr));
    }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 1rem;
      padding: 1rem 1.1rem;
      box-shadow: 0 12px 30px rgba(82, 63, 45, 0.07);
    }}
    .hero {{
      border-left: 0.45rem solid var(--accent);
      background: linear-gradient(135deg, var(--panel), #fff6f1);
    }}
    .meta {{ color: var(--muted); }}
    .pill {{
      display: inline-block;
      padding: 0.2rem 0.55rem;
      border-radius: 999px;
      background: var(--pill);
      color: var(--ink);
      font-size: 0.85rem;
      margin-right: 0.35rem;
    }}
    .facts {{
      width: 100%;
      border-collapse: collapse;
    }}
    .facts th, .facts td {{
      text-align: left;
      padding: 0.65rem 0.5rem;
      border-top: 1px solid var(--line);
      vertical-align: top;
    }}
    .facts thead th {{
      border-top: none;
      color: var(--muted);
      font-weight: 600;
      font-size: 0.9rem;
    }}
    code, pre {{
      font-family: "JetBrains Mono", "SFMono-Regular", monospace;
      font-size: 0.9rem;
    }}
    ul {{
      margin: 0.35rem 0 0 1rem;
      padding: 0;
    }}
    details summary {{
      cursor: pointer;
      color: var(--accent);
      margin-top: 0.4rem;
    }}
    pre {{
      background: #241e1a;
      color: #f8efe6;
      padding: 1rem;
      border-radius: 0.9rem;
      overflow: auto;
      max-height: 28rem;
    }}
    .muted {{ color: var(--muted); }}
  </style>
</head>
<body>
  <header>
    <h1>Seed-Codex Inspect Dashboard</h1>
    <p class="meta">把 <code>scripts/seed-codex inspect</code> 的可调项和只读事实分开看，方便快速判断这套 harness 现在到底是谁、能干什么、不会默认干什么。</p>
  </header>
  <main>
    <section class="card hero">
      <h2>Current Identity</h2>
      <p><span class="pill">{html.escape(seed_codex['intended_identity'])}</span><span class="pill">{html.escape(seed_codex['model_provider'])}:{html.escape(seed_codex['model'])}</span><span class="pill">effort={html.escape(seed_codex['model_reasoning_effort'])}</span></p>
      <p>主定位：先面对服务、路径、页面、peer、控制面这些实践问题，再决定是否需要更低层证据。</p>
    </section>

    <section class="card">
      <h2>Adjustable Surface</h2>
      { _html_table(adjustable_rows) }
    </section>

    <section class="card">
      <h2>Read-Only Facts</h2>
      { _html_table(readonly_rows) }
    </section>

    <section class="card">
      <h2>MCP Surface</h2>
      <div class="grid">{mcp_cards}</div>
    </section>

    <section class="card">
      <h2>Active Runtimes</h2>
      <div class="grid">{active_runtime_cards}</div>
    </section>

    <section class="card">
      <h2>Project Skills</h2>
      <div class="grid">{skill_cards}</div>
    </section>

    <section class="grid">
      <section class="card">
        <h2>Activation Chain</h2>
        <ul>{chain_rows}</ul>
      </section>
      <section class="card">
        <h2>Verification Surface</h2>
        <ul>{verify_rows}</ul>
      </section>
    </section>

    <section class="card">
      <h2>Command Semantics</h2>
      <table class="facts">
        <thead><tr><th>Command</th><th>Primary role</th><th>When to use</th><th>Not for</th></tr></thead>
        <tbody>{command_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Skill Semantics</h2>
      <table class="facts">
        <thead><tr><th>Skill</th><th>Primary role</th><th>Not for</th></tr></thead>
        <tbody>{skill_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Raw JSON</h2>
      <details>
        <summary>Show raw inspect payload</summary>
        <pre>{raw_json}</pre>
      </details>
    </section>
  </main>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed-Codex CODEX_HOME asset management")
    sub = parser.add_subparsers(dest="command", required=True)

    sync_parser = sub.add_parser("sync", help="Sync project Codex skills into CODEX_HOME")
    sync_parser.add_argument("--codex-home", required=True)

    inspect_parser = sub.add_parser("inspect", help="Inspect active Seed-Codex stack")
    inspect_parser.add_argument("--codex-home", required=True)
    inspect_parser.add_argument("--config", default="")
    inspect_parser.add_argument("--format", choices=["json", "markdown", "html"], default="markdown")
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
    elif args.format == "html":
        rendered = render_inspection_html(summary)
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
