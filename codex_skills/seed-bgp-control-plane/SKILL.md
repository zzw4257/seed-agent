---
name: "seed-bgp-control-plane"
description: "Use when the task is about BGP control-plane work in a running SEED lab: BIRD/FRR backend differences, ExaBGP tooling, route-table versus event observability, BGP path symptoms, or evidence-first reasoning about router behavior."
---

# Seed BGP Control Plane

Use this skill when the focus is BGP control-plane behavior, not generic service health.
Talk in terms of path behavior, peer health, visibility surfaces, and protocol evidence before dropping to daemon internals.

## Priorities

1. Identify which nodes are actual BGP speakers.
2. Distinguish the backend first:
   - BIRD
   - FRRouting
   - mixed BIRD/FRR runtime
   - ExaBGP auxiliary tool node
3. Start with high-level routing evidence before shell details.

## Recommended order

1. `routing_protocol_summary(auto)`
2. `routing_looking_glass`
3. `inventory_list_nodes`
4. `ops_exec` only for targeted `birdc`, `vtysh`, or ExaBGP log/config confirmation

## Interpretation rules

- `bgpd is not running` is a negative FRR signal, not successful FRR evidence.
- ExaBGP nodes are control-plane tools; do not confuse them with production routers.
- Route-table state and event streams answer different questions:
  - looking glass shows current routing state
  - ExaBGP event feeds show change over time
- If the user asks a practical question like “why is A to B not reaching”, connect control-plane evidence back to the observable path outcome.

## Quality bar

- Lead with the suspected fault domain or hottest anomaly, not with a full topology recap.
- Name the specific BGP speakers and their backend.
- State whether evidence came from route-table summary, looking glass, or process/config inspection.
- Prefer short ranked findings over long narrative tool transcripts.
- When read-only evidence is enough to narrow the issue, do that first before proposing shell-heavy follow-up.
- For FRR migration work, explain the interoperability boundary, not just that FRR exists.

## Read next when needed

- Backend and daemon evidence: [references/backend-evidence.md](references/backend-evidence.md)
- ExaBGP and looking-glass interpretation: [references/observability-surfaces.md](references/observability-surfaces.md)
- Live drill review points: [references/live-drill-review.md](references/live-drill-review.md)
