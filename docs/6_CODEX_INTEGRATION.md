# Codex CLI Integration Plan (Seed Agent “Outer Shell”)

This document proposes how to combine **OpenAI Codex CLI** (as a mature, operations-friendly CLI shell)
with the **SEED Agent** + **SeedOps MCP Server** stack to form a robust, scalable control plane for
**build (optional) + operate (primary)** workflows.

Scope of this branch: vendor upstream Codex for study and define a concrete integration blueprint.

**Project boundary (strict):** this integration is **Seed-Agent dedicated**.
Always use a dedicated `CODEX_HOME` (recommended: `./.codex-seed-agent`, from repo root).
Do **not** use global `~/.codex/config.toml` for this project.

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
- Codex is an MCP **client** that can connect to multiple MCP servers via a `config.toml` under `CODEX_HOME`.
- For this project, `CODEX_HOME` is always Seed-Agent dedicated (not global `~/.codex`).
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
- `seed_agent_run(request, workspace_hint, attach_hint, policy_profile)`
- `seed_agent_build(request, output_dir, ...)` (optional, future)
- `seed_agent_plan(request) -> playbook_yaml`
- `seed_agent_inventory_explain(...)` (optional, future)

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
1. Codex calls `seed_agent_run("attach to /path/to/output and summarize bgp", ...)`
2. Seed Agent:
   - ensures workspace exists + attached
   - refresh inventory
   - generates playbook YAML (selector defaults, timeouts, parallelism)
   - runs playbook as a job and follows it
   - returns structured summary + pointers to artifacts

**Artifact retrieval**
1. Codex calls `seed_agent_artifacts_download(job_id, out_dir)` (optional helper)
2. Seed Agent pulls via `artifact_read_chunk` and writes locally (or streams chunks back)

---

## 4) Codex config wiring (copy/paste)

Unified entrypoint:

```bash
./scripts/seed-codex up
./scripts/seed-codex ui
```

This starts both MCP servers, renders config, and launches Codex with the project profile.

This project uses a dedicated Codex home:

```bash
export CODEX_HOME=./.codex-seed-agent
# forbidden for this project: ~/.codex/config.toml
```

Config path is `$CODEX_HOME/config.toml`, using the `mcp_servers` map.

Generate config with helper script:

```bash
python scripts/render_codex_seed_config.py --write-codex-home --codex-home "$CODEX_HOME"
# generated config defaults to profile = "seed_codex_ops"
```

`seed_codex_ops` includes project-specialized defaults:
- TUI status line optimized for operations (`project-root`, `git-branch`, context/tokens)
- pragmatic response style with concise outputs
- `seed_agent` as primary tool path, `seedops` as read-only debug surface
- `web_search = "disabled"` by default for local deterministic workflows

Compatibility window (one milestone): `seed_agent_*` is canonical, while
legacy `seedagent_*` aliases remain available with deprecation metadata.

### 4.1 SeedOps server (direct)

```toml
[mcp_servers.seedops]
url = "http://127.0.0.1:8000/mcp"
bearer_token_env_var = "SEED_MCP_TOKEN"
required = false
tool_timeout_sec = 120
```

### 4.2 Seed Agent MCP server (recommended, to be added)

```toml
[mcp_servers.seedagent]
url = "http://127.0.0.1:8100/mcp"
bearer_token_env_var = "SEED_AGENT_MCP_TOKEN"
required = true
tool_timeout_sec = 300
```

Notes:
- `bearer_token_env_var` keeps secrets out of config.
- current default profile uses canonical `seed_agent_*` as primary and `seedops` as optional debug surface.

---

## 5) Seed Agent MCP server design (concrete proposal)

### 5.1 Entry point
- `seed-agent/serve_seedagent_http.py` (new)
  - requires `SEED_AGENT_MCP_TOKEN`
  - runs FastMCP streamable-http
  - exposes high-level tools below

### 5.2 Tools (v0, intentionally small)

1) `seed_agent_run(request: str, workspace_name: str = "lab1", attach_output_dir: str | None = None, attach_name_regex: str | None = None) -> str`
- returns JSON string:
  - resolved workspace_id
  - generated playbook_yaml
  - job_id + status
  - summary + artifact ids

2) `seed_agent_plan(request: str, defaults: dict = {}, workspace_hint: dict = {}) -> str`
- returns JSON string:
  - `playbook_yaml`
  - `selector_defaults`
  - warnings/questions

3) `seed_agent_policy_check(command: str) -> str`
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
3) `serve_seedagent_http.py` + `seedagent_mcp/` high-level MCP server (implemented)
4) Codex config and bootstrap helpers:
   - `configs/codex.seed.example.toml`
   - `scripts/render_codex_seed_config.py`
   - `scripts/seed-codex`
   - `scripts/seed_bootstrap_local.sh`

---

## 8) Implemented MVP status (2026-02-10)

Current branch now includes an OPS-only MVP for the recommended architecture:

- `Codex -> SeedAgent MCP -> SeedOps MCP`
- LLM-first planner with deterministic fallback templates
- automatic fallback on LLM playbook validation failure during `seed_agent_run`
- read-only-first policy checks for `ops_exec`
- optional end-to-end artifact download helper

### SeedAgent MCP tool surface

1) `seed_agent_run(request, workspace_name, attach_output_dir, attach_name_regex, policy_profile, follow_job, download_artifacts, artifacts_dir)`
2) `seed_agent_plan(request, workspace_name, attach_output_dir, attach_name_regex, policy_profile)`
3) `seed_agent_policy_check(command, policy_profile)`
4) `seed_agent_artifacts_download(job_id, out_dir, limit, chunk_bytes)`

### SeedOps capability discovery

SeedOps now exposes `seedops_capabilities()` so planners can discover:
- supported playbook action surface
- default execution limits
- available tool names

---

## 9) Platform task-engine extension (2026-02-18)

To move from one-off demos to platform reuse, the MCP surface now includes mission APIs:

1) `seed_agent_task_catalog(track="all", baseline="all")`
2) `seed_agent_task_begin(task_id, objective, workspace_name, attach_output_dir, attach_name_regex, context_json)`
3) `seed_agent_task_reply(session_id, answers_json)`
4) `seed_agent_task_execute(session_id, approval_token, follow_job, download_artifacts, artifacts_dir)`
5) `seed_agent_task_status(session_id)`

Design points:

- Task semantics are defined in YAML mission packs.
- Task session state is persisted in SQLite (`.seed-agent-runtime/task_sessions.db` by default).
- HITL is deterministic: `needs_input` for missing inputs, `awaiting_confirmation` for risky stages.
- Execution path still reuses `seed_agent_run` / SeedOps playbooks; task layer adds reusable intent/state handling.

User shell integration:

- `scripts/seed-codex mission list|start|reply|execute|status`
- `examples/agent-missions/` provides six reusable mission definitions (security/troubleshooting/research).
