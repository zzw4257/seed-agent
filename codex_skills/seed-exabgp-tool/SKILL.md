---
name: "seed-exabgp-tool"
description: "Use when the running SEED lab appears to contain an ExaBGP tool node, event sink, or ExaBGP dashboard. Use this skill to identify the ExaBGP node, confirm peer/config/event surfaces, and explain how the AI should treat it as a reusable control-plane tool rather than as a normal production router."
---

# Seed ExaBGP Tool

Use this skill when the user is asking about ExaBGP specifically, or when runtime evidence suggests there is a tool-like BGP node exposing:

- ExaBGP process state
- event logs
- announcement config
- dashboard or API surface

This skill exists to make the AI treat ExaBGP as a **tool node** with reusable control-plane value.

## When to use it

Use this skill when:

1. The user explicitly mentions ExaBGP
2. The runtime contains a node that looks like an ExaBGP control-plane tool
3. The task is to understand BGP event generation rather than only router state
4. The task is to inspect announcement config, event logs, or dashboard reachability

Do **not** use this skill as the default for every BGP task.
Use it when ExaBGP is the subject, the evidence source, or the reusable tool being evaluated.

## How the AI should use it

1. First identify whether the runtime has an ExaBGP-style node.
2. Confirm the peer router and local/peer AS relationship.
3. Confirm event/log/config/dashboard surfaces.
4. Explain how this node could be reused in later experiments.
5. Keep the answer focused on tool utility, evidence surfaces, and control-plane interpretation.

## Recommended order

1. `inventory_list_nodes`
2. `routing_protocol_summary(auto)`
3. `ops_logs` on the candidate ExaBGP node
4. targeted `ops_exec` for:
   - ExaBGP process check
   - config path check
   - dashboard listening socket
   - event file check

## Quality bar

- Name the ExaBGP tool node explicitly.
- State which router it peers with.
- State where config evidence came from.
- State where event evidence came from.
- State whether the dashboard is reachable.
- Explain why this is a tool node, not just “a host with a process”.

## Read next when needed

- Runtime discovery checklist: [references/discovery-checklist.md](references/discovery-checklist.md)
- How to interpret ExaBGP evidence surfaces: [references/evidence-surfaces.md](references/evidence-surfaces.md)
- Prompt patterns for AI use: [references/prompt-patterns.md](references/prompt-patterns.md)

