from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[3]
CATALOG_DIR = REPO_ROOT / "examples" / "agent-specific"
TASKS_DIR = REPO_ROOT / "examples" / "agent-missions" / "tasks"

sys.path.insert(0, str(REPO_ROOT / "mcp-server"))


_BASELINE_RE = re.compile(r"^([A-Z]\d{2})")


def _load_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _task_path(task_id: str) -> Path:
    return TASKS_DIR / f"{task_id}.yaml"


def _baseline_from_example_id(example_id: str) -> str:
    match = _BASELINE_RE.match(str(example_id or ""))
    assert match, f"example_id must start with baseline code: {example_id}"
    return match.group(1)


def _parse_command(raw: str) -> list[str]:
    return shlex.split(str(raw))


def _flag_value(tokens: list[str], flag: str) -> str | None:
    for index, token in enumerate(tokens):
        if token == flag and index + 1 < len(tokens):
            return tokens[index + 1]
    return None


def test_agent_specific_manifest_and_bundle_contracts():
    manifest_path = CATALOG_DIR / "manifest.yaml"
    readme_path = CATALOG_DIR / "README.md"

    assert manifest_path.exists()
    assert readme_path.exists()

    manifest = _load_yaml(manifest_path)
    assert manifest["version"] == 1
    bundles = manifest.get("bundles")
    assert isinstance(bundles, list)
    assert bundles

    seen_ids: set[str] = set()
    seen_slugs: set[str] = set()

    required_bundle_keys = {
        "id",
        "slug",
        "title",
        "source_examples",
        "runtime_contract",
        "tool_contract",
        "orchestration_contract",
        "skill_contract",
        "command_contract",
        "status",
    }

    for row in bundles:
        bundle_id = row["id"]
        slug = row["slug"]
        assert bundle_id not in seen_ids
        assert slug not in seen_slugs
        seen_ids.add(bundle_id)
        seen_slugs.add(slug)

        bundle_dir = CATALOG_DIR / slug
        bundle_path = bundle_dir / "bundle.yaml"
        bundle_readme = bundle_dir / "README.md"

        assert bundle_path.exists()
        assert bundle_readme.exists()

        bundle = _load_yaml(bundle_path)
        assert required_bundle_keys.issubset(bundle.keys())
        assert bundle["id"] == bundle_id
        assert bundle["slug"] == slug
        assert bundle["status"]["live_readiness"] in {"go", "conditional_go", "no_go"}

        source_examples = bundle["source_examples"]
        assert isinstance(source_examples, list)
        assert source_examples
        bundle_baselines = {_baseline_from_example_id(source["example_id"]) for source in source_examples}
        source_output_dirs: set[str] = set()
        for source in source_examples:
            output_dir = REPO_ROOT / source["output_dir"]
            assert output_dir.exists(), f"missing output dir for {bundle_id}: {output_dir}"
            source_output_dirs.add(str(source["output_dir"]))

        tool_contract = bundle["tool_contract"]
        assert tool_contract["high_level"]
        assert tool_contract["preferred_ops"]

        orchestration = bundle["orchestration_contract"]
        assert orchestration["primary_entry"]
        assert orchestration["canonical_loop"]

        skill_contract = bundle["skill_contract"]
        assert skill_contract["task_skill_patterns"]
        bundle_skill_patterns = set(skill_contract["task_skill_patterns"])

        command_contract = bundle["command_contract"]
        assert "interactive_ui" in command_contract
        interactive_tokens = _parse_command(command_contract["interactive_ui"])
        assert interactive_tokens[:2] == ["./scripts/seed-codex", "ui"]

        read_only_probe = command_contract.get("read_only_probe")
        assert isinstance(read_only_probe, str) and read_only_probe.strip()
        probe_tokens = _parse_command(read_only_probe)
        assert probe_tokens[:2] == ["./scripts/seed-codex", "run"]
        assert _flag_value(probe_tokens, "--workspace-name")
        assert _flag_value(probe_tokens, "--policy") == "read_only"
        assert _flag_value(probe_tokens, "--attach-output-dir") in source_output_dirs

        task_fallbacks: set[str] = set()
        structured_tasks = orchestration.get("structured_task_entry", []) or []

        for task_id in structured_tasks:
            task_path = _task_path(task_id)
            assert task_path.exists(), f"missing task file for {bundle_id}: {task_id}"
            task = _load_yaml(task_path)
            assert task["baseline"] in bundle_baselines
            assert set(task.get("skill_patterns") or []).issubset(bundle_skill_patterns)
            task_fallbacks.update(str(path) for path in task.get("fallback_playbooks") or [])

        deterministic_fallback = {str(path) for path in orchestration.get("deterministic_fallback", []) or []}
        if structured_tasks:
            assert deterministic_fallback == task_fallbacks

        for playbook_path in deterministic_fallback:
            assert (REPO_ROOT / playbook_path).exists(), f"missing playbook for {bundle_id}: {playbook_path}"

        for example in command_contract.get("mission_examples", []) or []:
            tokens = _parse_command(example)
            assert tokens[:2] == ["./scripts/seed-codex", "mission"]
            assert len(tokens) >= 3
            subcommand = tokens[2]
            if subcommand == "list":
                assert _flag_value(tokens, "--baseline") in bundle_baselines
                continue
            if subcommand == "start":
                assert _flag_value(tokens, "--task") in structured_tasks
                assert _flag_value(tokens, "--attach-output-dir") in source_output_dirs
                continue
            raise AssertionError(f"unsupported mission example for {bundle_id}: {example}")
