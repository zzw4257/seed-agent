# SEED Emulator LangGraph Agent

An AI agent built with LangGraph that can design and deploy network simulations using the SEED Emulator MCP Server.

## Architecture

```
seed-agent/
├── agent/              # Core agent logic
│   ├── graph.py        # LangGraph state machine (BUILD + OPS)
│   ├── state.py        # Agent state definitions
│   ├── core_nodes.py   # BUILD planner/executor/verifier
│   ├── nodes/          # Router, designers, SeedOps nodes, debugger, summarizer
│   ├── skills/         # YAML skill templates + renderer
│   └── seedops/        # SeedOps plan models (client-side)
├── mcp_client/         # MCP clients and SeedOps API wrapper
│   ├── client.py       # Direct import + Streamable-HTTP clients
│   └── seedops_api.py  # SeedOps JSON wrapper
├── seedops_cli.py      # No-LLM SeedOps CLI (automation)
├── main.py             # Natural language entry point (agent)
├── requirements.txt
└── README.md
```

## Setup

```bash
pip install -r requirements.txt
```

## Usage

```bash
# Option A (local dev): direct import mode (no HTTP)
export SEED_MCP_CLIENT_MODE=direct
export SEED_MCP_SERVER_DIR=../seed-email-service/mcp-server

# Then run the agent
python main.py "Create a 3-AS topology with BGP peering"
```

### Direct tool-call mode (no LLM)

If you already know the exact MCP tool call, you can run it directly.
The Router will bypass the LLM classifier for explicit tool calls:

```bash
python main.py 'workspace_list()'
python main.py 'get_topology_summary()'
```

### Human confirmation (safety)

By default, complex requests may go through a design + confirmation gate.
To run non-interactively:

```bash
export SEED_AGENT_AUTO_CONFIRM=1
```

### Stateful interactive session (multi-turn)

For a continuous session that keeps state between requests:

```bash
python run_interactive_mode.py
```

Tips:
- Use `:help` to list commands
- Use `:auto on|off` to toggle auto-confirm

### Remote-friendly (Streamable-HTTP) mode

Start the MCP server as a long-running HTTP service:

```bash
cd ../seed-email-service/mcp-server
export SEED_MCP_TOKEN=your-bearer-token
export FASTMCP_HOST=0.0.0.0 FASTMCP_PORT=8000 FASTMCP_STREAMABLE_HTTP_PATH=/mcp
python serve_http.py
```

Then point `seed-agent` at it:

```bash
export SEED_MCP_CLIENT_MODE=http
export SEED_MCP_URL=http://127.0.0.1:8000/mcp
export SEED_MCP_TOKEN=your-bearer-token
python main.py "Attach to an already-running network and summarize BGP status"
```

### Programmatic SeedOps wrapper

For scripts (no LLM), use `mcp_client.SeedOpsAPI` and JSON-returning tools:

```bash
python demo_seedops_http_ops.py /path/to/seedemu/output_dir
```

### SeedOps CLI (recommended for automation)

`seedops_cli.py` is a no-LLM CLI for operating already-running networks:

```bash
python seedops_cli.py workspace create --name lab1
python seedops_cli.py workspace attach-compose --workspace-name lab1 --output-dir /path/to/output
python seedops_cli.py inventory list-nodes --workspace-name lab1 --selector 'role: [Router, BorderRouter]'
python seedops_cli.py routing bgp-summary --workspace-name lab1 --selector 'role: [Router, BorderRouter]'
python seedops_cli.py playbook run --workspace-name lab1 --file ./playbook.yaml --follow
```

## Features

- Natural language → Network topology
- Automatic verification
- Error recovery
- Multi-step planning
