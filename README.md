# Seed Agent

`seed-agent` is the high-level intelligence and orchestration layer for SEED Emulator.
It supports natural-language planning, deterministic tool workflows, and a project-specialized
`seed-codex` outer shell that closes the loop:

`Codex -> SeedAgent MCP -> SeedOps MCP -> running SEED network`

---

## What this repository provides

- **LLM-driven agent** for BUILD/OPS flows via LangGraph.
- **SeedAgent MCP server** with stable high-level tools for external clients.
- **SeedOps client wrappers + CLI** for deterministic automation without LLM.
- **Policy-first OPS orchestration** (`read_only` default + blocking semantics).
- **Seed-Codex integration** using project-scoped `CODEX_HOME` only.

---

## Architecture (closed-loop view)

```text
User / seed-codex
        |
        v
seed-agent (this repo)
  - main.py / run_interactive_mode.py
  - serve_seedagent_http.py
  - seedagent_mcp/* (planner + policy + orchestration)
        |
        v
SEED repo/mcp-server (SeedOps)
  - workspaces / inventory / selectors
  - playbooks / jobs / artifacts
        |
        v
Docker/Compose simulation runtime
```

---

## Quick Start

### 1) Install

```bash
pip install -r requirements.txt
```

### 2) Configure env

```bash
cp .env.example .env
```

At minimum, prepare:

- `SEED_MCP_TOKEN` (SeedOps MCP auth)
- `SEED_AGENT_MCP_TOKEN` (SeedAgent MCP auth)
- LLM credentials/model if using natural-language planning

### 3) Bring up SeedOps + SeedAgent (one command)

Preferred public entrypoint from the integrated repo root:

```bash
cd /path/to/seed-email-service
scripts/seed-codex up
scripts/seed-codex ui
```

Subrepo-local entrypoint remains available for development:

```bash
./scripts/seed-codex up
```

The unified launcher:

- starts `mcp-server/serve_http.py` in the SEED repo root
- starts `serve_seedagent_http.py`
- generates project-scoped Codex config under `CODEX_HOME` (default `./.codex-seed-agent`)
- explicitly forbids global `~/.codex/config.toml`

### 4) Launch Codex UI (same command family)

```bash
./scripts/seed-codex chat

# same as chat:
./scripts/seed-codex ui

# If codex is not in PATH:
SEED_CODEX_BIN=/absolute/path/to/codex ./scripts/seed-codex chat
```

Useful subcommands:

- `./scripts/seed-codex status`
- `./scripts/seed-codex plan "Attach and summarize BGP health"`
- `./scripts/seed-codex run "Attach and refresh inventory then collect key evidence"`
- `./scripts/seed-codex verify --include-netops-run off`
- `./scripts/seed-codex logs seedagent`
- `./scripts/seed-codex down`

---

## Production Closed-Loop Usage

This is the normal daily workflow for operating real running labs.

### 1) Prepare env

```bash
export SEED_REPO_ROOT=/path/to/your/seed-repo

# Required auth
export SEED_MCP_TOKEN=your-seedops-token
export SEED_AGENT_MCP_TOKEN=your-seedagent-token

# LLM configuration (both styles are accepted)
export LLM_BASE_URL=https://your-openai-compatible-endpoint/v1
export LLM_API_KEY=your-llm-key
export LLM_MODEL=gpt-5.2

# Equivalent standard names also work:
# export OPENAI_API_BASE=...
# export OPENAI_API_KEY=...
```

### 2) Ensure target network is running

```bash
cd "${SEED_REPO_ROOT}"
docker-compose -f mcp-server/output_e2e_demo/docker-compose.yml up -d
```

### 3) Start SeedOps + SeedAgent MCP servers

```bash
cd "${SEED_REPO_ROOT}/subrepos/seed-agent"
./scripts/seed-codex up
./scripts/seed-codex status
```

### 3.1) One-command closed-loop verification (recommended before daily ops)

```bash
cd "${SEED_REPO_ROOT}/subrepos/seed-agent"
./scripts/seed-codex verify \
  --attach-output-dir "${SEED_REPO_ROOT}/mcp-server/output_e2e_demo" \
  --ops-policy net_ops \
  --include-task-catalog on \
  --include-netops-run on
```

The command runs:

- policy gate probes (`seed_agent_policy_check`, safe + risky)
- read-only planning/execution probes (`seed_agent_plan` + `seed_agent_run`)
- optional net_ops execution probe (`seed_agent_run --policy net_ops`)

and writes a JSON summary under `/tmp/seed-codex-verify/<timestamp>/summary.json`, with `overall_status=ok|error`.

### 4) Maintenance/operations via natural language

```bash
export SEED_MCP_CLIENT_MODE=http
export SEED_MCP_URL=http://127.0.0.1:8000/mcp
python main.py "Attach to ${SEED_REPO_ROOT}/mcp-server/output_e2e_demo and refresh inventory, summarize BGP and key logs"

# CLI-callable equivalent (auto attach detection, fewer params)
./scripts/seed-codex run "refresh inventory, summarize BGP and key logs"
```

### 5) Task-gated operation flow (optional)

```bash
cd "${SEED_REPO_ROOT}/subrepos/seed-agent"
./scripts/seed-codex mission list
./scripts/seed-codex mission start \
  --task TS_B00_BGP_FLAP_ROOTCAUSE \
  --objective "Diagnose instability and return verified recovery evidence" \
  --attach-output-dir "${SEED_REPO_ROOT}/mcp-server/output_e2e_demo"
# then follow mission reply/execute/status as prompted
```

### 6) Stop services

```bash
cd "${SEED_REPO_ROOT}/subrepos/seed-agent"
./scripts/seed-codex down
```

### 7) Minimal recovery for old Docker leftovers

`Pool overlaps`:

```bash
docker network rm \
  b29_output_net_151_net0 \
  b29_output_net_152_net0 \
  output_e2e_demo_net_150_net0 \
  red_blue_demo_net_100_link_web100_r100
```

`container name ... is already in use`: remove the conflicting old container(s), then rerun `docker-compose up -d`.

---

## Runtime Modes

### A) Agent mode (natural language)

```bash
export SEED_MCP_CLIENT_MODE=http
export SEED_MCP_URL=http://127.0.0.1:8000/mcp
python main.py "Attach to /path/to/output and summarize BGP"
```

### B) Interactive session (stateful multi-turn)

```bash
python run_interactive_mode.py
```

Tips:

- `:help` list commands
- `:auto on|off` toggle auto confirmation

### C) Deterministic automation (no LLM)

```bash
python seedops_cli.py workspace create --name lab1
python seedops_cli.py workspace attach-compose --workspace-name lab1 --output-dir /path/to/output
python seedops_cli.py routing bgp-summary --workspace-name lab1 --selector 'role: [Router, BorderRouter]'
```

### D) Direct MCP tool-call passthrough

```bash
python main.py 'workspace_list()'
python main.py 'get_topology_summary()'
```

---

## SeedAgent MCP API surface

`serve_seedagent_http.py` exposes two high-level API groups:

- `seed_agent_run(...)`
- `seed_agent_plan(...)`
- `seed_agent_policy_check(...)`
- `seed_agent_artifacts_download(...)`
- `seed_agent_task_catalog(...)`
- `seed_agent_task_begin(...)`
- `seed_agent_task_reply(...)`
- `seed_agent_task_execute(...)`
- `seed_agent_task_status(...)`

Response statuses are machine-routable:

- `ok`
- `needs_input`
- `awaiting_confirmation`
- `blocked`
- `upstream_error`
- `timeout`
- `error`

`seed_agent_run` behavior is deterministic under planner drift:

- LLM plan is attempted first.
- If SeedOps validation rejects the generated playbook, service auto-switches to template fallback and continues execution.
- Response `warnings` explicitly record this downgrade.

---

## Seed-Codex project specialization

This repository ships a dedicated Codex profile (`seed_codex_ops`) with:

- project-scoped config (`CODEX_HOME=./.codex-seed-agent`)
- high-level tool preference (`seed_agent_*` first)
- read-only-first behavioral guidance for OPS requests
- concise Chinese operator-style output defaults

Unified entrypoint (`scripts/seed-codex`) supports:

- `up`: start SeedOps + SeedAgent + render project config
- `chat`: interactive Codex session (recommended default, alias of `ui`)
- `plan`: compile plan from one request string
- `run`: execute one request string with sensible defaults
- `ui`: run Codex with `seed_codex_ops` profile and project-scoped `CODEX_HOME`
  - lookup order: `SEED_CODEX_BIN` -> project-built `third_party/codex/codex-rs/target/{release,debug}/codex` -> `codex` in `PATH` -> VSCode extension bundled binary
- `verify`: closed-loop capability probe (policy gate + planning + execution)
- `status` / `logs` / `down`: daily ops lifecycle
- `mission`: task-engine workflow (`list/start/reply/execute/status`)

Compatibility window (one milestone):

- Canonical tools: `seed_agent_*`
- Legacy aliases: `seedagent_*` (deprecated, removed in next milestone)

Generate config:

```bash
export CODEX_HOME=./.codex-seed-agent
python scripts/render_codex_seed_config.py --write-codex-home --codex-home "$CODEX_HOME"
```

Related files:

- `configs/codex.seed.example.toml`
- `configs/codex.seed.generated.toml`
- `scripts/render_codex_seed_config.py`
- `scripts/seed-codex`
- `scripts/seed_bootstrap_local.sh`

---

## Repository map

```text
seed-agent/
├── agent/                # LangGraph workflow and node implementations
├── llm/                  # Model provider wiring
├── mcp_client/           # SeedOps client wrappers
├── seedagent_mcp/        # SeedAgent MCP contracts/planner/policy/service
├── scripts/              # Bootstrap + config generation utilities
├── tests/                # Unit tests for policy/planner/tools
├── main.py               # Agent entry
├── run_interactive_mode.py
├── seedops_cli.py        # deterministic ops CLI
└── serve_seedagent_http.py
```

---

## Documentation

- Docs entry: `docs/README.md`
- Runtime and operations: `docs/4_RUNTIME_OPERATIONS.md`
- SeedOps operating guide: `docs/5_SEEDOPS_AGENT.md`
- Codex integration and boundaries: `docs/6_CODEX_INTEGRATION.md`

Cross-repo reference:

- SeedOps server manual: `../../docs/user_manual/mcp_seedops.md`

---

## Quality checks

```bash
pytest -q
```
