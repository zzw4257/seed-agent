# SEED Emulator LangGraph Agent

An AI agent built with LangGraph that can design and deploy network simulations using the SEED Emulator MCP Server.

## Architecture

```
seed-agent/
├── agent/           # Core agent logic
│   ├── graph.py     # LangGraph state machine
│   ├── nodes.py     # Agent nodes (planner, executor, verifier)
│   ├── tools.py     # MCP tool wrappers
│   └── state.py     # Agent state definitions
├── mcp_client/      # MCP client for SEED server
│   └── client.py    # MCP protocol client
├── main.py          # Entry point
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
