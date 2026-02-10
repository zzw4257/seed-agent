#!/usr/bin/env python3
"""SeedOps CLI (no LLM): operate already-running SEED networks via MCP.

This CLI talks to the MCP server via the configured client mode:
- direct: imports server.py locally
- http: Streamable-HTTP + Bearer token

Configure via env vars (see README/.env.example):
- SEED_MCP_CLIENT_MODE=direct|http|auto
- SEED_MCP_SERVER_DIR=...
- SEED_MCP_URL=... and SEED_MCP_TOKEN=... (http mode)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from mcp_client.seedops_api import SeedOpsAPI, SeedOpsError


TERMINAL_JOB_STATUSES = {"succeeded", "succeeded_with_errors", "failed", "canceled", "interrupted"}


def _json_print(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _parse_yaml(value: str) -> Any:
    try:
        return yaml.safe_load(value)
    except Exception as e:
        raise argparse.ArgumentTypeError(f"Invalid YAML/JSON: {e}") from e


def _resolve_workspace_id(api: SeedOpsAPI, *, workspace_id: str | None, name: str | None) -> str:
    if workspace_id:
        return workspace_id
    if name:
        rows = api.workspace_list().get("workspaces", [])
        for w in rows:
            if isinstance(w, dict) and w.get("name") == name:
                return str(w.get("workspace_id"))
        raise SeedOpsError(f"workspace not found by name: {name}")
    raise SeedOpsError("Provide --workspace-id or --workspace-name")


def cmd_workspace_create(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    res = api.workspace_create(args.name)
    _json_print(res)
    return 0


def cmd_workspace_list(_args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    res = api.workspace_list()
    _json_print(res)
    return 0


def cmd_workspace_get(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    res = api.workspace_get(ws_id)
    _json_print(res)
    return 0


def cmd_workspace_attach_compose(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    res = api.workspace_attach_compose(ws_id, args.output_dir)
    _json_print(res)
    return 0


def cmd_workspace_attach_labels(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    res = api.workspace_attach_labels(ws_id, args.name_regex, label_prefix=args.label_prefix)
    _json_print(res)
    return 0


def cmd_workspace_refresh(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    res = api.workspace_refresh(ws_id)
    _json_print(res)
    return 0


def cmd_inventory_list_nodes(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    selector = args.selector if args.selector is not None else {}
    if selector is None:
        selector = {}
    res = api.inventory_list_nodes(ws_id, selector=selector)
    _json_print(res)
    return 0


def cmd_ops_exec(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    selector = args.selector or {}
    res = api.ops_exec(
        ws_id,
        selector,
        args.command,
        timeout_seconds=args.timeout_seconds,
        parallelism=args.parallelism,
        max_output_chars=args.max_output_chars,
    )
    _json_print(res)
    return 0


def cmd_routing_bgp_summary(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    selector = args.selector or {}
    res = api.routing_bgp_summary(ws_id, selector)
    _json_print(res)
    return 0


def cmd_playbook_validate(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    playbook_yaml = Path(args.file).read_text(encoding="utf-8")
    res = api.playbook_validate(playbook_yaml)
    _json_print(res)
    return 0


def cmd_playbook_run(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    ws_id = _resolve_workspace_id(api, workspace_id=args.workspace_id, name=args.workspace_name)
    playbook_yaml = Path(args.file).read_text(encoding="utf-8")
    res = api.playbook_run(ws_id, playbook_yaml)
    _json_print(res)

    if args.follow:
        job_id = str(res.get("job_id") or "")
        if not job_id:
            raise SeedOpsError("playbook_run did not return job_id")
        while True:
            j = api.job_get(job_id)["job"]
            status = j.get("status")
            if status in TERMINAL_JOB_STATUSES:
                _json_print({"job": j})
                break
            time.sleep(0.5)

    return 0


def cmd_job_get(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    res = api.job_get(args.job_id)
    _json_print(res)
    return 0


def cmd_job_steps(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    res = api.job_steps_list(args.job_id, since_step_id=args.since_step_id, limit=args.limit)
    _json_print(res)
    return 0


def cmd_artifacts_list(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    res = api.artifacts_list(args.job_id, limit=args.limit)
    _json_print(res)
    return 0


def cmd_artifact_download(args: argparse.Namespace) -> int:
    api = SeedOpsAPI()
    res = api.download_artifact(args.artifact_id, out_path=args.out, chunk_bytes=args.chunk_bytes)
    _json_print(res)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="seedops_cli", description="SeedOps control plane CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    # workspace
    ws = sub.add_parser("workspace", help="Workspace operations")
    ws_sub = ws.add_subparsers(dest="subcmd", required=True)

    ws_create = ws_sub.add_parser("create", help="Create a workspace")
    ws_create.add_argument("--name", required=True)
    ws_create.set_defaults(func=cmd_workspace_create)

    ws_list = ws_sub.add_parser("list", help="List workspaces")
    ws_list.set_defaults(func=cmd_workspace_list)

    ws_get = ws_sub.add_parser("get", help="Get workspace")
    ws_get.add_argument("--workspace-id")
    ws_get.add_argument("--workspace-name")
    ws_get.set_defaults(func=cmd_workspace_get)

    ws_attach = ws_sub.add_parser("attach-compose", help="Attach workspace to compose output dir")
    ws_attach.add_argument("--workspace-id")
    ws_attach.add_argument("--workspace-name")
    ws_attach.add_argument("--output-dir", required=True)
    ws_attach.set_defaults(func=cmd_workspace_attach_compose)

    ws_labels = ws_sub.add_parser("attach-labels", help="Attach workspace via docker labels scan")
    ws_labels.add_argument("--workspace-id")
    ws_labels.add_argument("--workspace-name")
    ws_labels.add_argument("--name-regex", required=True)
    ws_labels.add_argument("--label-prefix", default="org.seedsecuritylabs.seedemu.meta.")
    ws_labels.set_defaults(func=cmd_workspace_attach_labels)

    ws_refresh = ws_sub.add_parser("refresh", help="Refresh inventory for workspace")
    ws_refresh.add_argument("--workspace-id")
    ws_refresh.add_argument("--workspace-name")
    ws_refresh.set_defaults(func=cmd_workspace_refresh)

    # inventory
    inv = sub.add_parser("inventory", help="Inventory queries")
    inv_sub = inv.add_subparsers(dest="subcmd", required=True)

    inv_list = inv_sub.add_parser("list-nodes", help="List nodes")
    inv_list.add_argument("--workspace-id")
    inv_list.add_argument("--workspace-name")
    inv_list.add_argument("--selector", type=_parse_yaml, default={})
    inv_list.set_defaults(func=cmd_inventory_list_nodes)

    # ops
    ops = sub.add_parser("ops", help="Batch operations")
    ops_sub = ops.add_subparsers(dest="subcmd", required=True)

    ops_exec = ops_sub.add_parser("exec", help="Batch exec")
    ops_exec.add_argument("--workspace-id")
    ops_exec.add_argument("--workspace-name")
    ops_exec.add_argument("--selector", type=_parse_yaml, default={})
    ops_exec.add_argument("--command", required=True)
    ops_exec.add_argument("--timeout-seconds", type=int, default=30)
    ops_exec.add_argument("--parallelism", type=int, default=20)
    ops_exec.add_argument("--max-output-chars", type=int, default=8000)
    ops_exec.set_defaults(func=cmd_ops_exec)

    # routing
    routing = sub.add_parser("routing", help="Routing checks")
    routing_sub = routing.add_subparsers(dest="subcmd", required=True)

    bgp = routing_sub.add_parser("bgp-summary", help="Aggregate BGP protocol status via birdc")
    bgp.add_argument("--workspace-id")
    bgp.add_argument("--workspace-name")
    bgp.add_argument("--selector", type=_parse_yaml, default={})
    bgp.set_defaults(func=cmd_routing_bgp_summary)

    # playbook
    pb = sub.add_parser("playbook", help="YAML playbooks / jobs")
    pb_sub = pb.add_subparsers(dest="subcmd", required=True)

    pb_val = pb_sub.add_parser("validate", help="Validate a playbook YAML file")
    pb_val.add_argument("--file", required=True)
    pb_val.set_defaults(func=cmd_playbook_validate)

    pb_run = pb_sub.add_parser("run", help="Run a playbook YAML file")
    pb_run.add_argument("--workspace-id")
    pb_run.add_argument("--workspace-name")
    pb_run.add_argument("--file", required=True)
    pb_run.add_argument("--follow", action="store_true")
    pb_run.set_defaults(func=cmd_playbook_run)

    # job
    job = sub.add_parser("job", help="Job status and steps")
    job_sub = job.add_subparsers(dest="subcmd", required=True)

    job_get = job_sub.add_parser("get", help="Get a job")
    job_get.add_argument("--job-id", required=True)
    job_get.set_defaults(func=cmd_job_get)

    job_steps = job_sub.add_parser("steps", help="List job steps")
    job_steps.add_argument("--job-id", required=True)
    job_steps.add_argument("--since-step-id", type=int, default=0)
    job_steps.add_argument("--limit", type=int, default=200)
    job_steps.set_defaults(func=cmd_job_steps)

    # artifacts
    arts = sub.add_parser("artifacts", help="Artifacts")
    arts_sub = arts.add_subparsers(dest="subcmd", required=True)

    arts_list = arts_sub.add_parser("list", help="List artifacts for a job")
    arts_list.add_argument("--job-id", required=True)
    arts_list.add_argument("--limit", type=int, default=200)
    arts_list.set_defaults(func=cmd_artifacts_list)

    art_dl = arts_sub.add_parser("download", help="Download an artifact by id")
    art_dl.add_argument("--artifact-id", required=True)
    art_dl.add_argument("--out", required=True)
    art_dl.add_argument("--chunk-bytes", type=int, default=65536)
    art_dl.set_defaults(func=cmd_artifact_download)

    return p


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except SeedOpsError as e:
        print(f"SeedOps error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

