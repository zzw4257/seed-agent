"""Executor node for SeedOps plans."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List

from agent.seedops.models import SeedOpsPlan
from agent.state import ToolCall
from mcp_client.seedops_api import SeedOpsAPI, SeedOpsError


_TERMINAL = {"succeeded", "succeeded_with_errors", "failed", "canceled", "interrupted"}


def _as_text(data: Any, *, max_chars: int = 8000) -> str:
    s = json.dumps(data, indent=2, ensure_ascii=False)
    if len(s) <= max_chars:
        return s
    return s[:max_chars] + "\n...[truncated]"


def seedops_executor_node(state: dict) -> Dict[str, Any]:
    plan_raw = state.get("seedops_plan")
    if not plan_raw:
        return {"error_message": "No seedops_plan found in state", "is_complete": True}

    try:
        plan = SeedOpsPlan.model_validate(plan_raw)
    except Exception as e:
        return {"error_message": f"Invalid seedops_plan: {e}", "is_complete": True}

    api = SeedOpsAPI()
    tool_calls: List[ToolCall] = list(state.get("tool_calls") or [])

    def record(tool_name: str, args: dict, result: Any, *, ok: bool = True) -> None:
        tool_calls.append(
            ToolCall(
                tool_name=tool_name,
                arguments=args,
                result=_as_text(result),
                success=bool(ok),
            )
        )

    try:
        # Ensure workspace exists (by name)
        ws_list = api.workspace_list()
        record("workspace_list", {}, ws_list, ok=True)

        ws_id = None
        for w in ws_list.get("workspaces", []) or []:
            if isinstance(w, dict) and w.get("name") == plan.workspace.name:
                ws_id = str(w.get("workspace_id"))
                break

        if not ws_id:
            created = api.workspace_create(plan.workspace.name)
            record("workspace_create", {"name": plan.workspace.name}, created, ok=True)
            ws_id = str(created.get("workspace_id"))

        if not ws_id:
            raise SeedOpsError("Failed to resolve workspace_id")

        # Save session context
        seedops_ctx = dict(state.get("seedops") or {})
        seedops_ctx.setdefault("workspaces_by_name", {})
        if isinstance(seedops_ctx["workspaces_by_name"], dict):
            seedops_ctx["workspaces_by_name"][plan.workspace.name] = ws_id
        seedops_ctx["active_workspace_name"] = plan.workspace.name
        seedops_ctx["active_workspace_id"] = ws_id

        # Attach if requested
        if plan.workspace.attach:
            if plan.workspace.attach.type == "compose":
                res = api.workspace_attach_compose(ws_id, plan.workspace.attach.output_dir or "")
                record(
                    "workspace_attach_compose",
                    {"workspace_id": ws_id, "output_dir": plan.workspace.attach.output_dir},
                    res,
                    ok=True,
                )
            else:
                res = api.workspace_attach_labels(ws_id, plan.workspace.attach.name_regex or "", label_prefix=plan.workspace.attach.label_prefix)
                record(
                    "workspace_attach_labels",
                    {
                        "workspace_id": ws_id,
                        "name_regex": plan.workspace.attach.name_regex,
                        "label_prefix": plan.workspace.attach.label_prefix,
                    },
                    res,
                    ok=True,
                )

        # Validate playbook
        v = api.playbook_validate(plan.playbook_yaml)
        valid = bool(v.get("valid", True))
        record("playbook_validate", {"playbook_yaml": "<omitted>"}, v, ok=valid)
        if not valid:
            raise SeedOpsError(f"playbook_validate failed: {v.get('error') or 'invalid playbook'}")

        # Run playbook
        run = api.playbook_run(ws_id, plan.playbook_yaml)
        record("playbook_run", {"workspace_id": ws_id, "playbook_yaml": "<omitted>"}, run, ok=True)
        job_id = str(run.get("job_id") or "")
        if not job_id:
            raise SeedOpsError("playbook_run did not return job_id")

        seedops_ctx["last_job_id"] = job_id

        # Follow job
        last_steps_id = 0
        if plan.follow_job:
            poll = float(plan.executor.get("poll_interval_seconds", 0.5) if isinstance(plan.executor, dict) else 0.5)
            deadline_seconds = float(plan.executor.get("timeout_seconds", 300) if isinstance(plan.executor, dict) else 300)
            deadline = time.monotonic() + max(1.0, deadline_seconds)
            while True:
                j = api.job_get(job_id)
                status = (j.get("job") or {}).get("status")
                if status in _TERMINAL:
                    record("job_get", {"job_id": job_id}, j, ok=True)
                    break
                if time.monotonic() > deadline:
                    record("job_get", {"job_id": job_id}, j, ok=False)
                    raise SeedOpsError(f"Job follow timed out (status={status})")
                time.sleep(max(0.1, poll))

            steps = api.job_steps_list(job_id, since_step_id=0, limit=200)
            record("job_steps_list", {"job_id": job_id, "since_step_id": 0, "limit": 200}, steps, ok=True)

        # Artifacts
        arts = api.artifacts_list(job_id, limit=200)
        record("artifacts_list", {"job_id": job_id, "limit": 200}, arts, ok=True)

        downloaded = []
        if plan.download_artifacts:
            out_dir = plan.artifacts_dir.rstrip("/")
            for a in arts.get("artifacts", []) or []:
                if not isinstance(a, dict):
                    continue
                artifact_id = str(a.get("artifact_id") or "")
                name = str(a.get("name") or "artifact")
                if not artifact_id:
                    continue
                out_path = f"{out_dir}/{job_id}/{name}"
                dl = api.download_artifact(artifact_id, out_path=out_path)
                downloaded.append(dl)
            record("download_artifacts", {"job_id": job_id, "dir": plan.artifacts_dir}, {"downloaded": downloaded}, ok=True)

        return {
            "seedops": seedops_ctx,
            "tool_calls": tool_calls,
            "last_result": f"SeedOps job {job_id} finished",
            "verification_result": None,
            "error_message": None,
            "is_complete": True,
            "phase": state.get("phase"),
        }

    except Exception as e:
        return {
            "tool_calls": tool_calls,
            "error_message": str(e),
            "is_complete": True,
        }
