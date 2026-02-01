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
1. Prints User Request.
2. Shows Planner/Router decisions.
3. Streams Tool Executions (✓/✗).
4. Displays Final Summary.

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
