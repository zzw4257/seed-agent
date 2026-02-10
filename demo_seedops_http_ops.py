#!/usr/bin/env python3
"""Demo: operate an already-running SEED network via SeedOps over Streamable-HTTP.

Prereqs:
- Start the server: ../seed-email-service/mcp-server/serve_http.py
- Export in this shell:
  - SEED_MCP_CLIENT_MODE=http
  - SEED_MCP_URL=http://127.0.0.1:8000/mcp
  - SEED_MCP_TOKEN=...

Usage:
  python demo_seedops_http_ops.py /path/to/seedemu/output_dir
"""

from __future__ import annotations

import json
import os
import sys
import time

from mcp_client.seedops_api import SeedOpsAPI


TERMINAL_STATUSES = {"succeeded", "succeeded_with_errors", "failed", "canceled", "interrupted"}


def _ensure_workspace(api: SeedOpsAPI, name: str) -> str:
    ws_list = api.workspace_list().get("workspaces", [])
    for w in ws_list:
        if isinstance(w, dict) and w.get("name") == name:
            return str(w.get("workspace_id"))
    ws = api.workspace_create(name)
    return str(ws["workspace_id"])


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python demo_seedops_http_ops.py /path/to/output_dir")
        return 2

    output_dir = os.path.abspath(sys.argv[1])
    api = SeedOpsAPI()

    workspace_id = _ensure_workspace(api, "lab1")
    attach = api.workspace_attach_compose(workspace_id, output_dir)
    print(json.dumps(attach, indent=2))

    playbook = f"""
version: 1
name: bgp_check
defaults:
  selector: {{ role: ["BorderRouter", "Router"] }}
  timeout_seconds: 20
  parallelism: 20
steps:
  - action: workspace_refresh
    id: refresh
  - action: routing_bgp_summary
    id: bgp
    save_as: bgp_summary
"""

    job = api.playbook_run(workspace_id, playbook)
    job_id = str(job.get("job_id"))
    print(f"Started job_id={job_id}")

    # Poll until terminal status.
    while True:
        j = api.job_get(job_id)["job"]
        status = j.get("status")
        if status in TERMINAL_STATUSES:
            print(json.dumps(j, indent=2))
            break
        time.sleep(0.5)

    arts = api.artifacts_list(job_id).get("artifacts", [])
    print(f"artifacts: {len(arts)}")
    if arts:
        print("First artifact:", json.dumps(arts[0], indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

