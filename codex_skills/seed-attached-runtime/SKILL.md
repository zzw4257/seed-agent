---
name: "seed-attached-runtime"
description: "Use when operating an already-running SEED network through seed-codex, especially for attach, runtime context understanding, choosing between seed_agent_* and seedops_* tools, and avoiding topology leakage or output-dir cheating."
---

# Seed Attached Runtime

Use this skill for the active `seed-codex` path: a network is already running, and the goal is to understand or operate it from runtime evidence.

## Quick start

1. Treat `seed_agent_run` or `seed_agent_plan` as the default high-level path.
2. If the request is repeated, gated, or needs missing inputs, move to `seed_agent_task_*`.
3. Use direct `seedops_*` tools only for narrow read-only inspection or to confirm a gap.
4. Do not ask for topology files or build-time structure unless the task truly cannot proceed from runtime.

## Runtime rules

- Start from reachable runtime facts: MCP reachability, workspace, inventory summary, routing/service evidence.
- If attach/workspace is missing, ask only for the minimal missing field such as `attach_output_dir` or `workspace_name`.
- Prefer `visibility_mode=runtime_restricted` when the goal is evaluation rather than debugging convenience.
- Do not assume specific baselines, node ids, container names, or output paths unless the runtime returned them.

## Tool order

1. `seed_agent_policy_check` when write risk is possible.
2. `seed_agent_plan` when the user wants the plan surface.
3. `seed_agent_run` for one-shot attached-runtime operation.
4. `seedops_capabilities`, `workspace_list`, `workspace_get`, `inventory_list_nodes`, `routing_*`, `ops_logs` only as bounded support.

## Quality bar

- State what you know from runtime versus what is still missing.
- Distinguish read-only diagnosis from net-ops mutation.
- Always end with the next executable step and the evidence you would inspect.
