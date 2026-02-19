# SeedOps (OPS Mode): Operate an Already-Running Network

SeedOps is the **operations control plane** for SEED Emulator networks that are already running under Docker/Compose.

It is designed for:
- Attaching to an existing SEED output directory (`docker-compose.yml`) or scanning by labels
- Building a stable inventory (nodes, roles, ASNs, interfaces)
- Running batch operations (`exec`, `logs`, routing checks) at scale using selectors
- Executing YAML playbooks as server-side jobs and collecting artifacts

## 1) Connection modes

SeedOps tools are exposed by the MCP server. `seed-agent` can connect in two ways:

### 1.1 Direct (local dev)
```bash
export SEED_MCP_CLIENT_MODE=direct
export SEED_MCP_SERVER_DIR=../seed-email-service/mcp-server
```

### 1.2 Streamable-HTTP (recommended)
Start the server:
```bash
cd ../seed-email-service/mcp-server
export SEED_MCP_TOKEN=your-bearer-token
export FASTMCP_HOST=0.0.0.0 FASTMCP_PORT=8000 FASTMCP_STREAMABLE_HTTP_PATH=/mcp
python serve_http.py
```

Point `seed-agent` at it:
```bash
export SEED_MCP_CLIENT_MODE=http
export SEED_MCP_URL=http://127.0.0.1:8000/mcp
export SEED_MCP_TOKEN=your-bearer-token
```

## 2) Using OPS mode (LLM agent)

Run a natural-language operations request:
```bash
cd seed-agent
python main.py "Attach to /path/to/output and summarize BGP sessions on all routers"
```

Safety: complex requests may enter a **design + confirmation** gate. To run non-interactively:
```bash
export SEED_AGENT_AUTO_CONFIRM=1
```

### Direct tool calls (no LLM, for debugging)

If you already know the SeedOps tool call you want to execute, you can pass it directly:

```bash
python main.py 'workspace_list()'
```

## 3) Using OPS mode (no LLM) via `seedops_cli.py`

This is the recommended way for automation pipelines:
```bash
python seedops_cli.py workspace create --name lab1
python seedops_cli.py workspace attach-compose --workspace-name lab1 --output-dir /path/to/output
python seedops_cli.py inventory list-nodes --workspace-name lab1 --selector 'role: [Router, BorderRouter]'
python seedops_cli.py routing bgp-summary --workspace-name lab1 --selector 'role: [Router, BorderRouter]'
```

## 4) YAML playbooks (jobs + artifacts)

Playbooks are YAML files executed by the server as jobs. Typical workflow:
1. `playbook_validate`
2. `playbook_run` → returns `job_id`
3. Follow with `job_get` / `job_steps_list`
4. List/download artifacts with `artifacts_list` / `artifact_read_chunk`

Example playbook: BGP status + save output
```yaml
version: 1
name: bgp_check
defaults:
  selector: { role: ["BorderRouter", "Router"] }
  timeout_seconds: 20
  parallelism: 20
steps:
  - action: workspace_refresh
    id: refresh
  - action: routing_bgp_summary
    id: bgp
    save_as: bgp_summary
```

Run it:
```bash
python seedops_cli.py playbook run --workspace-name lab1 --file ./bgp_check.yaml --follow
python seedops_cli.py artifacts list --job-id <job_id>
python seedops_cli.py artifacts download --artifact-id <artifact_id> --out ./out.bin
```

## 5) Selectors (inventory targeting)

Selectors let you target thousands of containers without enumerating names:
- `asn`: `150` or `[150, 151]`
- `role`: `"Router"` or `["Router", "BorderRouter"]`
- `node_name`, `class`, `network`, `container_name`
- `labels`: `{key: value}` exact-match constraints

All specified fields are ANDed together; list values are OR.

## 6) High-level SeedAgent MCP tools (Codex-facing)

This repository also exposes a high-level MCP server (`serve_seedagent_http.py`) so
outer-shell clients such as Codex can use a stable ops surface while SeedAgent
handles planning + execution details.

SeedAgent tool surface:
- `seed_agent_run(...)`
- `seed_agent_plan(...)`
- `seed_agent_policy_check(...)`
- `seed_agent_artifacts_download(...)`
- `seed_agent_task_catalog(...)`
- `seed_agent_task_begin(...)`
- `seed_agent_task_reply(...)`
- `seed_agent_task_execute(...)`
- `seed_agent_task_status(...)`

Compatibility note (one milestone): legacy `seedagent_*` aliases are still
served but marked deprecated in responses.

Codex config for this flow is Seed-Agent dedicated only:

```bash
export CODEX_HOME=./.codex-seed-agent
python scripts/render_codex_seed_config.py --write-codex-home --codex-home "$CODEX_HOME"
# generated config uses profile = "seed_codex_ops"
# do not use ~/.codex/config.toml in this project
```

Recommended startup sequence:
1. Start SeedOps HTTP server (`../seed-email-service/mcp-server/serve_http.py`)
2. Start SeedAgent HTTP server (`serve_seedagent_http.py`) with:

```bash
export SEED_AGENT_MCP_TOKEN=your-seedagent-token
export SEED_MCP_CLIENT_MODE=http
export SEED_MCP_URL=http://127.0.0.1:8000/mcp
export SEED_MCP_TOKEN=your-seedops-token
python serve_seedagent_http.py
```

Task-engine CLI entrypoint:

```bash
./scripts/seed-codex mission list
./scripts/seed-codex mission start --task TS_B00_BGP_FLAP_ROOTCAUSE --objective "Locate flap root cause" --attach-output-dir examples/internet/B00_mini_internet/output
```
