---
name: "seed-task-runtime-loop"
description: "Use when the user wants structured SEED mission/task execution on a running network, including task catalog lookup, missing-input collection, approval gating, rollback-aware execution, and task status/report tracking."
---

# Seed Task Runtime Loop

Use this skill when the request should go through the task contract instead of free-form chat.

## When to use it

- The user wants a repeatable mission flow.
- The task needs explicit required inputs before execution.
- The action may require approval, rollback, or evidence packaging.
- You need a stable demo path with `begin -> reply -> execute -> status`.

## Canonical loop

1. `seed_agent_task_catalog` to find the right task.
2. `seed_agent_task_begin` with objective, workspace, and attach info.
3. Collect only the missing fields returned by the task session.
4. If the task is risky, wait for the approval token.
5. `seed_agent_task_execute`.
6. `seed_agent_task_status` for final state, decision log, and report summary.

When the runtime is already uniquely attached, do not turn the conversation into a path-hunting exercise.
Stay focused on the practical task objective.
Treat the default workspace as implicit in ordinary UI dialogue; only surface workspace naming when the user is explicitly managing multiple runtimes or asks for task-contract details.

## Guardrails

- Do not skip `task_begin`; the contract lives there.
- Do not promise mutation if the task is read-only.
- For rollback-required tasks, explicitly confirm that the fallback path or execution plan contains rollback.
- Use the task report summary as the primary success signal, not the conversation tone.
- Do not leak task-contract boilerplate such as workspace setup checklists into a normal runtime conversation unless the user explicitly asks for setup instructions.

## Read next when needed

- Task begin/reply/execute discipline: [references/task-contract.md](references/task-contract.md)
- How to read task outcomes and reports: [references/report-reading.md](references/report-reading.md)
