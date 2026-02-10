# Codex CLI Integration Plan (Seed Agent “Outer Shell”)

This document proposes how to combine **OpenAI Codex CLI** (as a mature, operations-friendly CLI shell)
with the **SEED Agent** + **SeedOps MCP Server** stack to form a robust, scalable control plane for
**build (optional) + operate (primary)** workflows.

Scope of this branch: vendor upstream Codex for study and define a concrete integration blueprint.

---

## 0) What we already have (baseline)

### Server-side (seed-email-service)
- `mcp-server/serve_http.py` runs the FastMCP server as **Streamable-HTTP**.
- SeedOps tools provide:
  - **Workspace attach** (compose output_dir / labels)
  - **Inventory** + **selectors**
  - **Batch ops** (`ops_exec`, `ops_logs`, `routing_bgp_summary`)
  - **Jobs/playbooks/artifacts** (Phase 2-style async ops)
- Auth is **Bearer Token** (static), no OAuth dependency.

### Client/Agent-side (seed-agent)
- A LangGraph agent with a Router that supports:
  - `mode=BUILD|OPS`
  - `complexity=SIMPLE|PATTERN|SCENARIO|QUERY`
- A no-LLM automation path:
  - explicit tool-call input (e.g. `workspace_list()`) bypasses LLM classification
  - `seedops_cli.py` for deterministic automation (recommended for pipelines)
- SeedOps execution path:
  - planner produces a JSON plan that contains a YAML playbook
  - executor runs playbooks as jobs, follows status, optionally downloads artifacts

The missing piece is a **production-grade “outer shell”** that standardizes:
- multi-session workflows, job tracking, artifact retrieval UX
- policy / permissions / audit UX
- connecting to multiple MCP servers (and selecting tool sets)
- repeatable task entrypoints (macros/skills) without embedding heavy planning everywhere

Codex CLI is a strong candidate for that shell.

---

## 1) Why Codex CLI is a good outer shell

From upstream Codex (vendored as a submodule under `third_party/codex`):
- Codex is an MCP **client** that can connect to multiple MCP servers via `~/.codex/config.toml`.
- Codex supports **Streamable-HTTP** MCP servers with `bearer_token` or `bearer_token_env_var`.
- Codex has an execution-policy/sandbox stack (notably `shell-tool-mcp`) that separates:
  - sandboxed execution
  - privileged escalation with explicit approval
  - logging and policy enforcement

For SEED operations, we can reuse the same *design principles*:
- **safe-by-default** tool exposure (allowlist/denylist)
- **explicit escalation** for risky ops (e.g., destructive commands in containers)
- **one UX** for “attach → observe → act → collect artifacts”

---

## 2) Integration options

### Option A (minimal): Codex CLI talks directly to SeedOps MCP server

This turns Codex into the primary interface. The user writes instructions, Codex calls tools:
- `workspace_attach_compose(...)`
- `playbook_run(...)`
- `job_get(...)`
- `artifact_read_chunk(...)`

Pros:
- simplest wiring
- best UX immediately (Codex TUI)
- no additional services

Cons:
- Codex will do its own planning; domain-specific “ops best practices” need to be encoded as prompts/skills
- no SEED-specific session semantics beyond what the server provides

Recommended when:
- you want the shell first, and are comfortable iterating on prompts/skills

### Option B (recommended): Codex CLI → Seed-Agent-as-MCP → SeedOps MCP server

Make `seed-agent` a **thin MCP server** that exposes a few **high-level tools**:
- `seedagent_ops(request, workspace_hint, attach_hint, policy_profile)`
- `seedagent_build(request, output_dir, ...)` (optional)
- `seedagent_playbook_compile(request) -> playbook_yaml`
- `seedagent_explain_inventory(...)`

Then Codex CLI uses these higher-level tools, while the Seed Agent internally:
- generates safe playbooks
- follows jobs
- fetches artifacts
- applies policy checks consistently

Pros:
- Codex provides the shell UX; Seed Agent provides domain intelligence and guardrails
- clearer “product boundary”: Codex is UI/orchestrator, Seed Agent is SEED-specific control logic
- easier to maintain stable behavior at scale (playbook-first, job-first)

Cons:
- introduces one more hop/service
- requires careful timeout + streaming design for long-running ops

### Option C: Seed Agent launches Codex CLI as a subprocess

Not recommended:
- mixes responsibilities (UI, policy, and domain intelligence)
- harder to debug and operationalize

---

## 3) Recommended architecture (Option B)

### 3.1 Services

1) **SeedOps MCP Server** (already implemented)
- long-running Streamable-HTTP server
- SQLite state, inventory/workspaces, jobs, artifacts

2) **Seed Agent MCP Server** (new, lightweight)
- long-running Streamable-HTTP server
- connects to SeedOps MCP server as a client (HTTP or direct)
- exposes a small, stable, high-level tool surface for operators

3) **Codex CLI** (outer shell)
- connects to both:
  - `seedops` server (optional, for low-level access)
  - `seedagent` server (recommended, for high-level flows)

### 3.2 Control flows

**Attach + Observe + Act**
1. Codex calls `seedagent_ops("attach to /path/to/output and summarize bgp", ...)`
2. Seed Agent:
   - ensures workspace exists + attached
   - refresh inventory
   - generates playbook YAML (selector defaults, timeouts, parallelism)
   - runs playbook as a job and follows it
   - returns structured summary + pointers to artifacts

**Artifact retrieval**
1. Codex calls `seedagent_artifacts_download(job_id, out_dir)` (optional helper)
2. Seed Agent pulls via `artifact_read_chunk` and writes locally (or streams chunks back)

---

## 4) Codex config wiring (copy/paste)

Codex uses `~/.codex/config.toml` and the `mcp_servers` map.

### 4.1 SeedOps server (direct)

```toml
[mcp_servers.seedops]
url = "http://127.0.0.1:8000/mcp"
bearer_token_env_var = "SEED_MCP_TOKEN"
required = true
tool_timeout_sec = 60
```

### 4.2 Seed Agent MCP server (recommended, to be added)

```toml
[mcp_servers.seedagent]
url = "http://127.0.0.1:8100/mcp"
bearer_token_env_var = "SEED_AGENT_MCP_TOKEN"
required = false
tool_timeout_sec = 300
```

Notes:
- `bearer_token_env_var` keeps secrets out of config.
- keep SeedOps as `required=true` and Seed Agent optional while iterating.

---

## 5) Seed Agent MCP server design (concrete proposal)

### 5.1 Entry point
- `seed-agent/serve_seedagent_http.py` (new)
  - requires `SEED_AGENT_MCP_TOKEN`
  - runs FastMCP streamable-http
  - exposes high-level tools below

### 5.2 Tools (v0, intentionally small)

1) `seedagent_ops(request: str, workspace_name: str = "lab1", attach_output_dir: str | None = None, attach_name_regex: str | None = None) -> str`
- returns JSON string:
  - resolved workspace_id
  - generated playbook_yaml
  - job_id + status
  - summary + artifact ids

2) `seedagent_compile_playbook(request: str, defaults: dict = {}, workspace_hint: dict = {}) -> str`
- returns JSON string:
  - `playbook_yaml`
  - `selector_defaults`
  - warnings/questions

3) `seedagent_policy_check(command: str) -> str`
- returns JSON string:
  - `{allowed: true|false, reason: "...", requires_confirmation: true|false}`

Rationale:
- keep surface area tiny; let SeedOps server remain the source of truth for execution.
- Seed Agent primarily compiles safe playbooks and enforces policy.

---

## 6) Policy/robustness upgrades inspired by Codex

Codex’s shell MCP uses “sandbox + escalation” for safe execution. For SeedOps:

### 6.1 Command policy for `ops_exec`
- Define profiles:
  - `read_only`: allow `ip`, `ss`, `birdc`, `ping`, `traceroute`, `tcpdump -c ...` (bounded)
  - `net_ops`: additionally allow `ip route add/del`, `birdc configure`, etc
  - `danger`: anything allowed, but always requires confirmation

### 6.2 Bounded execution defaults
- enforce default `timeout_seconds`, `max_output_chars`, `parallelism`
- enforce selector safeguards (empty list = match nothing)

### 6.3 “Approval gates” for risky actions
- For interactive shells (Codex or seed-agent):
  - when policy says “requires_confirmation”, force a user confirmation step before running

---

## 7) Deliverables for this branch (Codex integration branch)

1) `third_party/codex` submodule (done)
2) This integration blueprint (this doc)
3) (Next) A minimal `seedagent` MCP server skeleton + config snippet
4) (Next) A small set of Codex-friendly operational “recipes” (playbook templates + prompts)

