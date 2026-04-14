---
name: "seed-behavior-verification"
description: "Use when proving that seed-codex really works before demos or regressions, especially for runtime-awareness checks, policy-gate checks, fallback detection, evidence review, and distinguishing real success from weak or partial success."
---

# Seed Behavior Verification

Use this skill when the goal is to prove the agent behavior, not just to produce an answer.

## Verification ladder

1. Confirm the stack is wired correctly: config/profile/MCP reachability.
2. Run a read-only runtime-awareness probe first.
3. Inspect whether the result used the intended path:
   - `preferred_entrypoint`
   - `planner_mode`
   - `fallback_used`
   - `verification_status`
   - evidence/artifact presence
4. Only then move to riskier task or net-ops execution.

## Recommended checks

- `scripts/seed-codex inspect` for active prompt/MCP/skill surface.
- `scripts/seed-codex probe-context` to verify attached-runtime awareness with the model in the loop.
- `scripts/seed-codex verify` for closed-loop regression.
- `seed_agent_policy_check` before any mutation claim.
- `job_get`, `job_steps_list`, `artifacts_list`, `artifact_read` when you need proof rather than a summary.

## Quality rules

- A successful attach is not enough; verify that the agent returned concrete runtime evidence.
- A completed task is not enough; verify that the action matched the contract and risk gate.
- If the planner fell back, say so explicitly and explain whether that is acceptable for the current goal.
- Judge the behavior by what it did to understand or solve the practical runtime problem, not by how many container commands it emitted.

## Read next when needed

- Verification checklist: [references/verification-checklist.md](references/verification-checklist.md)
- How to judge fallback and evidence quality: [references/fallback-review.md](references/fallback-review.md)
