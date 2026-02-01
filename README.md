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
# Start the SEED MCP server first
cd ../seed-email-service/mcp-server
python server.py

# Then run the agent
python main.py "Create a 3-AS topology with BGP peering"
```

## Features

- Natural language → Network topology
- Automatic verification
- Error recovery
- Multi-step planning
