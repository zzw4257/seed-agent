---
name: "seed-bgp-looking-glass"
description: "Use when the task is about BGP looking glass behavior, route-table visibility, event-view dashboards, or continuous checking of BGP observability surfaces in a running SEED lab. Use this skill to distinguish current route state from event flow and to keep checking whether both observability surfaces remain healthy."
---

# Seed BGP Looking Glass

Use this skill when the user wants to understand, compare, or keep checking BGP observability surfaces.

This skill covers both:

- classic route-table looking glass views
- ExaBGP-style event dashboards

## When to use it

Use this skill when:

1. The user mentions looking glass
2. The user mentions a BGP dashboard or page behavior
3. The task is to compare route state vs event stream
4. The task is to keep checking whether these surfaces remain healthy over time

## How the AI should use it

1. Identify the route-state surface first.
2. Identify the event-view surface second.
3. Explain what each surface answers.
4. If asked to keep checking, repeatedly verify:
   - page reachability
   - process/listen state
   - event file freshness or route-state updates
5. Report state view and event view separately.

## Recommended order

1. `routing_protocol_summary(auto)`
2. `routing_looking_glass`
3. `ops_logs`
4. targeted `ops_exec` for page/process/socket confirmation

## Quality bar

- State the route-state URL or endpoint
- State the event-view URL or endpoint
- Explain the difference between state and event evidence
- If doing continuous checks, report health as a short checklist rather than dumping raw logs

## Read next when needed

- Surface comparison rules: [references/state-vs-event.md](references/state-vs-event.md)
- Continuous health checklist: [references/continuous-checks.md](references/continuous-checks.md)
- Prompt patterns for AI use: [references/prompt-patterns.md](references/prompt-patterns.md)

