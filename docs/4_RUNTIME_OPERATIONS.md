# Runtime Operations Guide

## 1. Environment Setup

### 1.1 Prerequisites
- Linux OS (Ubuntu 22.04+ recommended)
- Python 3.10+
- Docker & Docker Compose
- SEED Emulator installed (Python package)

### 1.2 Configuration (`.env`)
The system requires a `.env` file in the root directory.

```bash
# LLM Provider Configuration (MIMO Example)
MIMO_API_KEY=sk-xxxxxx
OPENAI_API_KEY=sk-xxxxxx  # LiteLLM uses this standard env var
OPENAI_API_BASE=https://api.xiaomimimo.com/v1

# Agent Settings
LLM_MODEL=openai/mimo-v2-flash
LLM_TEMPERATURE=0.1
LLM_MAX_TOKENS=4096
```

## 2. Execution Modes

### 2.1 Interactive Agent (CLI)
The main entry point for natural language interaction.

```bash
cd seed-agent
python main.py "Create a BGP hijack lab with AS 100, 200, 300"
```

**Flow**:
1. Router classifies request (BUILD vs OPS).
2. For complex requests, generates a design and asks for confirmation.
3. Executes tool calls (BUILD) or runs SeedOps playbooks as jobs (OPS).
4. Displays a final summary report.

**Non-interactive** (skip confirmation gate):
```bash
export SEED_AGENT_AUTO_CONFIRM=1
```

**Direct tool-call** (no LLM planning):
```bash
python main.py 'workspace_list()'
```

### 2.1.1 Stateful interactive session (Teacher Mode)

For a continuous multi-turn session that keeps state between requests:

```bash
python run_interactive_mode.py
```

Built-in commands:
- `:help` to show all commands
- `:tools [filter]` to list tools
- `:seedops ws` to list workspaces
- `:auto on|off` to toggle auto-confirm in-session

### 2.2 Direct Tool Testing
For debugging MCP tools without the LLM layer.

```bash
python tests/test_mcp_tools.py
```
Validates:
- MCP Client connection
- Basic tool functionality (`create_as`, `connect_nodes`, etc.)
- Topology rendering

### 2.3 Unit Testing
Runs the pytest suite for internal logic verification.

```bash
python -m pytest tests/
```
Suites:
- `tests/test_agent.py`: Graph state logic.
- `tests/test_skills.py`: YAML loader and renderer.
- `tests/test_mcp_integration.py`: End-to-end tool chains.

### 2.4 SeedOps CLI (No LLM, recommended for automation)
Operate an already-running network without the LLM agent:

```bash
export SEED_MCP_CLIENT_MODE=http
export SEED_MCP_URL=http://127.0.0.1:8000/mcp
export SEED_MCP_TOKEN=...

python seedops_cli.py workspace create --name lab1
python seedops_cli.py workspace attach-compose --workspace-name lab1 --output-dir /path/to/output
python seedops_cli.py routing bgp-summary --workspace-name lab1 --selector 'role: [Router, BorderRouter]'
python seedops_cli.py playbook run --workspace-name lab1 --file ./playbook.yaml --follow
```

### 2.5 SeedAgent MCP (Codex-facing high-level server)

Recommended one-command startup:

```bash
cd seed-agent
./scripts/seed-codex up
```

Equivalent manual startup (debug mode):

```bash
# In seed-email-service/mcp-server
export SEED_MCP_TOKEN=...
export FASTMCP_HOST=127.0.0.1 FASTMCP_PORT=8000 FASTMCP_STREAMABLE_HTTP_PATH=/mcp
python serve_http.py

# In seed-agent
export SEED_AGENT_MCP_TOKEN=...
export SEED_MCP_CLIENT_MODE=http
export SEED_MCP_URL=http://127.0.0.1:8000/mcp
export SEED_MCP_TOKEN=...
python serve_seedagent_http.py
```

Tools exposed by SeedAgent MCP:
- `seed_agent_run`
- `seed_agent_plan`
- `seed_agent_policy_check`
- `seed_agent_artifacts_download`
- `seed_agent_task_catalog`
- `seed_agent_task_begin`
- `seed_agent_task_reply`
- `seed_agent_task_execute`
- `seed_agent_task_status`

Compatibility note (one milestone): legacy `seedagent_*` aliases are still
available but deprecated.

Codex config must be project-scoped (Seed-Agent dedicated), not global:

```bash
export CODEX_HOME=./.codex-seed-agent
python scripts/render_codex_seed_config.py --write-codex-home --codex-home "$CODEX_HOME"
# generated config uses profile = "seed_codex_ops"
# forbidden for this repo workflow: ~/.codex/config.toml
```

Unified lifecycle commands:

```bash
./scripts/seed-codex status
./scripts/seed-codex ui
./scripts/seed-codex mission list
./scripts/seed-codex down
```

## 3. Verification Workflow

### 3.1 Docker E2E Testing
After the agent renders a simulation, the output is a Docker project (usually in `output/` or `mcp-server/output_e2e_phase2`).

**Manual Verification**:
1. Check generated files:
   ```bash
   ls -la output/
   # Should contain: docker-compose.yml, container dirs (r100, h100...)
   ```

2. Start Simulation:
   ```bash
   cd output/
   docker-compose up -d
   ```
   *Note: Port 179 (BGP) conflicts may occur if multiple routers run in host networking mode or share namespaces.*

3. Verify Connectivity:
   ```bash
   docker exec h100 ping -c 3 10.200.0.1
   ```

### 3.2 Troubleshooting
- **"Address already in use"**: Usually check for rogue `bird` processes or container conflicts on Port 179.
- **LLM Errors**: Verify `provider.py` prefix (e.g., `openai/`) matches `LLM_MODEL`.
- **MCP Errors**: Check specific tool arguments match `core_nodes.py` mappings.
