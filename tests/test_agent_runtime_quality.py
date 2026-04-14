from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from pathlib import Path

import yaml

from task_engine.models import TaskDefinition


REPO_ROOT = Path(__file__).resolve().parents[3]
CATALOG_DIR = REPO_ROOT / "examples" / "agent-specific"
TASKS_DIR = REPO_ROOT / "examples" / "agent-missions" / "tasks"
SEEDOPS_TOOLS_FILE = REPO_ROOT / "mcp-server" / "seedops" / "__init__.py"
SEEDAGENT_TOOLS_FILE = REPO_ROOT / "subrepos" / "seed-agent" / "seedagent_mcp" / "server.py"
SEEDOPS_PLAYBOOKS_FILE = REPO_ROOT / "mcp-server" / "seedops" / "playbooks.py"
SEED_CODEX_SCRIPT = REPO_ROOT / "scripts" / "seed-codex"
EXPERIMENT_TABLE_SCRIPT = REPO_ROOT / "scripts" / "render_agent_experiment_table.py"

_READ_ONLY_MUTATION_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in [
        r"\btc\s+qdisc\s+(add|change|replace|del)\b",
        r"\bbirdc\s+configure\b",
        r"\bvtysh\b.*\bconfigure\s+terminal\b",
        r"\bip\s+(route|addr|link)\s+(add|del|set|replace)\b",
        r"\biptables\b",
        r"\bnft\b",
        r"\bsysctl\s+-w\b",
        r"\b(systemctl|service)\s+(start|stop|restart|reload)\b",
        r"\b(kill|pkill|killall)\b",
        r"\b(ifup|ifdown)\b",
    ]
]
_RISK_ACTIONS = {"inject_fault", "bgp_announce_prefix", "bgp_withdraw_prefix"}
_RISK_SCOPING_KEYS = {"node_id", "asn", "node_name"}


def _load_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _load_bundles() -> list[dict]:
    manifest = _load_yaml(CATALOG_DIR / "manifest.yaml")
    return list(manifest.get("bundles") or [])


def _load_task(task_id: str) -> TaskDefinition:
    return TaskDefinition.model_validate(_load_yaml(TASKS_DIR / f"{task_id}.yaml"))


def _tool_names_from_register_tools(path: Path, receiver_name: str) -> set[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    register_tools = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "register_tools"
    )
    out: set[str] = set()
    for node in register_tools.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            func = decorator.func
            if not isinstance(func, ast.Attribute) or func.attr != "tool":
                continue
            if isinstance(func.value, ast.Name) and func.value.id == receiver_name:
                out.add(node.name)
    return out


def _playbook_actions(task: TaskDefinition) -> list[tuple[Path, list[dict]]]:
    out: list[tuple[Path, list[dict]]] = []
    for raw_path in task.fallback_playbooks:
        path = REPO_ROOT / raw_path
        playbook = _load_yaml(path)
        out.append((path, list(playbook.get("steps") or [])))
    return out


def _literal_set_from_assign(path: Path, target_name: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        if node.targets[0].id != target_name:
            continue
        value = ast.literal_eval(node.value)
        return {str(item) for item in value}
    raise AssertionError(f"failed to load {target_name} from {path}")


def _effective_selector(playbook: dict, step: dict):
    selector = step.get("selector")
    if selector is not None:
        return selector
    defaults = playbook.get("defaults") or {}
    return defaults.get("selector")


def _is_selector_bounded(selector) -> bool:
    if not isinstance(selector, dict) or not selector:
        return False
    for key in _RISK_SCOPING_KEYS:
        if key not in selector:
            continue
        value = selector.get(key)
        if value is None:
            continue
        if isinstance(value, (list, tuple, set, dict)) and not value:
            continue
        if value == "":
            continue
        return True
    return False


def _write_compose_output(output_dir: Path, *, container_name: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    compose = {
        "services": {
            "svc": {
                "image": "busybox",
                "container_name": container_name,
            }
        }
    }
    (output_dir / "docker-compose.yml").write_text(yaml.safe_dump(compose, sort_keys=False), encoding="utf-8")


def _compose_container_names(output_dir: Path) -> list[str]:
    compose = _load_yaml(output_dir / "docker-compose.yml")
    names: list[str] = []
    for service in (compose.get("services") or {}).values():
        if not isinstance(service, dict):
            continue
        name = str(service.get("container_name") or "").strip()
        if name:
            names.append(name)
    return names


def _write_fake_docker(tmp_path: Path, inspect_map: dict[str, dict[str, str]]) -> Path:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    docker_path = fake_bin / "docker"
    docker_path.write_text(
        "\n".join(
            [
                "#!/usr/bin/env python3",
                "import json",
                "import os",
                "import sys",
                "mapping = json.loads(os.environ.get('FAKE_DOCKER_INSPECT_MAP', '{}'))",
                "argv = sys.argv[1:]",
                "if argv and argv[0] == 'inspect':",
                "    name = argv[-1]",
                "    meta = mapping.get(name)",
                "    if meta is None:",
                "        raise SystemExit(1)",
                "    print(f\"true|{meta['workdir']}|{meta['config']}\")",
                "    raise SystemExit(0)",
                "raise SystemExit(1)",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    docker_path.chmod(0o755)
    return fake_bin


def _seed_codex_env(tmp_path: Path, *, inspect_map: dict[str, dict[str, str]], extra_env: dict[str, str]) -> dict[str, str]:
    fake_bin = _write_fake_docker(tmp_path, inspect_map)
    env = dict(os.environ)
    env.update(extra_env)
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    env["FAKE_DOCKER_INSPECT_MAP"] = json.dumps(inspect_map)
    env["SEED_EMAIL_DIR"] = str(REPO_ROOT)
    env["CODEX_HOME"] = str(REPO_ROOT / "subrepos" / "seed-agent" / ".codex-seed-agent")
    env["SEED_CONTEXT_SCAN_LIMIT"] = "0"
    return env


def test_agent_specific_bundles_match_registered_tools_and_runtime_outputs():
    seedops_tools = _tool_names_from_register_tools(SEEDOPS_TOOLS_FILE, "mcp")
    seedagent_tools = _tool_names_from_register_tools(SEEDAGENT_TOOLS_FILE, "app")
    supported_actions = _literal_set_from_assign(SEEDOPS_PLAYBOOKS_FILE, "SUPPORTED_ACTIONS")

    assert "seed_agent_run" in seedagent_tools
    assert "seed_agent_task_execute" in seedagent_tools
    assert "routing_protocol_summary" in seedops_tools
    assert "workspace_refresh" in seedops_tools

    for row in _load_bundles():
        bundle = _load_yaml(CATALOG_DIR / row["slug"] / "bundle.yaml")
        tool_contract = bundle["tool_contract"]
        orchestration = bundle["orchestration_contract"]

        assert set(tool_contract.get("high_level") or []).issubset(seedagent_tools)
        assert set(tool_contract.get("preferred_ops") or []).issubset(seedops_tools)
        assert set(tool_contract.get("risky_ops") or []).issubset(supported_actions | seedops_tools)
        assert orchestration["primary_entry"] in set(tool_contract.get("high_level") or [])

        for source in bundle.get("source_examples") or []:
            output_dir = REPO_ROOT / str(source["output_dir"])
            compose_path = output_dir / "docker-compose.yml"
            env_path = output_dir / ".env"

            assert compose_path.exists(), f"missing compose file for {row['id']}: {compose_path}"
            assert env_path.exists(), f"missing .env for {row['id']}: {env_path}"

            compose = _load_yaml(compose_path)
            services = compose.get("services")
            assert isinstance(services, dict) and services, f"compose has no services: {compose_path}"

        for legacy_path in ((bundle.get("legacy_compat") or {}).get("showcase_paths") or []):
            assert (REPO_ROOT / legacy_path).exists(), f"missing legacy showcase path for {row['id']}: {legacy_path}"


def test_seed_codex_wrapper_help_surface_is_available():
    assert SEED_CODEX_SCRIPT.exists()
    assert os.access(SEED_CODEX_SCRIPT, os.X_OK)

    for argv, needle in [
        ([str(SEED_CODEX_SCRIPT), "help"], "Usage: scripts/seed-codex"),
        ([str(SEED_CODEX_SCRIPT), "mission", "help"], "Usage: scripts/seed-codex mission"),
        ([str(SEED_CODEX_SCRIPT), "experiment-table", "--format", "markdown", "--bundles", "Z12,Z13,Z14"], "| Bundle | Source | Status |"),
    ]:
        result = subprocess.run(
            argv,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        assert needle in result.stdout


def test_experiment_table_script_lists_key_bgp_showcases():
    assert EXPERIMENT_TABLE_SCRIPT.exists()
    result = subprocess.run(
        [str(EXPERIMENT_TABLE_SCRIPT), "--format", "markdown", "--bundles", "Z12,Z13,Z14"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "Z12" in result.stdout
    assert "Z13" in result.stdout
    assert "Z14" in result.stdout
    assert "FRR drill" in result.stdout or "FRR" in result.stdout


def test_read_only_task_fallbacks_keep_shell_commands_observational():
    for task_path in sorted(TASKS_DIR.glob("*.yaml")):
        task = TaskDefinition.model_validate(_load_yaml(task_path))
        if "act" in task.stages:
            continue

        for playbook_path, steps in _playbook_actions(task):
            actions = {str(step.get("action") or "") for step in steps}
            assert not (actions & _RISK_ACTIONS), (
                f"{task.task_id} is read-only but {playbook_path.name} still includes risky actions: {sorted(actions & _RISK_ACTIONS)}"
            )
            for step in steps:
                if str(step.get("action") or "") != "ops_exec":
                    continue
                command = str(step.get("command") or "")
                for pattern in _READ_ONLY_MUTATION_PATTERNS:
                    assert not pattern.search(command), (
                        f"{task.task_id} read-only fallback contains mutating shell command in {playbook_path.name}: {pattern.pattern}"
                    )


def test_mutating_fallbacks_are_scope_bounded_and_rollback_ordered():
    for task_path in sorted(TASKS_DIR.glob("*.yaml")):
        task = TaskDefinition.model_validate(_load_yaml(task_path))
        if "act" not in task.stages:
            continue

        for raw_path in task.fallback_playbooks:
            playbook_path = REPO_ROOT / raw_path
            playbook = _load_yaml(playbook_path)
            steps = list(playbook.get("steps") or [])
            mutation_indices: list[int] = []
            rollback_indices: list[int] = []

            for index, step in enumerate(steps):
                action = str(step.get("action") or "")
                if action == "bgp_announce_prefix":
                    assert _is_selector_bounded(_effective_selector(playbook, step)), (
                        f"{task.task_id} risky BGP action is not scope-bounded in {playbook_path.name}"
                    )
                    mutation_indices.append(index)
                    continue
                if action == "bgp_withdraw_prefix":
                    rollback_indices.append(index)
                    continue
                if action != "inject_fault":
                    continue

                assert _is_selector_bounded(_effective_selector(playbook, step)), (
                    f"{task.task_id} risky fault action is not scope-bounded in {playbook_path.name}"
                )
                fault_type = str(step.get("fault_type") or "")
                if fault_type == "reset":
                    rollback_indices.append(index)
                elif fault_type:
                    mutation_indices.append(index)

            if task.rollback_required:
                assert mutation_indices, f"{task.task_id} requires rollback but no mutation step was found"
                assert rollback_indices, f"{task.task_id} requires rollback but no rollback step was found"
                assert min(rollback_indices) > min(mutation_indices), (
                    f"{task.task_id} rollback appears before mutation in {playbook_path.name}"
                )


def test_seed_codex_status_and_context_print_active_runtime_metadata(tmp_path: Path):
    output_dir = REPO_ROOT / "examples" / "basic" / "A14_bgp_event_looking_glass" / "output"
    inspect_map = {
        name: {
            "workdir": str(output_dir),
            "config": str(output_dir / "docker-compose.yml"),
        }
        for name in _compose_container_names(output_dir)
    }
    env = _seed_codex_env(
        tmp_path,
        inspect_map=inspect_map,
        extra_env={"A14_ACTIVE_OUTPUT_DIR": str(output_dir)},
    )

    for argv in ([str(SEED_CODEX_SCRIPT), "status"], [str(SEED_CODEX_SCRIPT), "context"]):
        result = subprocess.run(
            argv,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        assert "bundle=Z14" in result.stdout
        assert "source=A14_bgp_event_looking_glass" in result.stdout
        assert f"output_dir={output_dir}" in result.stdout


def test_seed_codex_single_baseline_guard_blocks_multiple_active_runtimes(tmp_path: Path):
    output_a = tmp_path / "baseline-a" / "output"
    output_b = tmp_path / "baseline-b" / "output"
    _write_compose_output(output_a, container_name="guard-a")
    _write_compose_output(output_b, container_name="guard-b")

    inspect_map = {
        "guard-a": {"workdir": str(output_a), "config": str(output_a / "docker-compose.yml")},
        "guard-b": {"workdir": str(output_b), "config": str(output_b / "docker-compose.yml")},
    }
    env = _seed_codex_env(
        tmp_path,
        inspect_map=inspect_map,
        extra_env={
            "ALPHA_OUTPUT_DIR": str(output_a),
            "BETA_OUTPUT_DIR": str(output_b),
        },
    )

    result = subprocess.run(
        [
            str(SEED_CODEX_SCRIPT),
            "mission",
            "start",
            "--task",
            "TS_A12_FRR_BACKEND_AUDIT",
            "--objective",
            "guard negative path",
            "--attach-output-dir",
            str(output_a),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode != 0
    assert "single-baseline guard blocked mission start" in result.stderr
    assert "multiple active runtimes were detected" in result.stderr


def test_seed_codex_single_baseline_guard_blocks_attach_mismatch(tmp_path: Path):
    active_output = tmp_path / "active" / "output"
    requested_output = tmp_path / "requested" / "output"
    _write_compose_output(active_output, container_name="guard-active")
    _write_compose_output(requested_output, container_name="guard-requested")

    inspect_map = {
        "guard-active": {"workdir": str(active_output), "config": str(active_output / "docker-compose.yml")},
        "guard-requested": {"workdir": str(requested_output), "config": str(requested_output / "docker-compose.yml")},
    }
    env = _seed_codex_env(
        tmp_path,
        inspect_map=inspect_map,
        extra_env={"ACTIVE_OUTPUT_DIR": str(active_output)},
    )

    result = subprocess.run(
        [
            str(SEED_CODEX_SCRIPT),
            "mission",
            "start",
            "--task",
            "TS_A12_FRR_BACKEND_AUDIT",
            "--objective",
            "guard mismatch path",
            "--attach-output-dir",
            str(requested_output),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode != 0
    assert "single-baseline guard blocked mission start" in result.stderr
    assert "active runtime does not match requested attach output dir" in result.stderr
