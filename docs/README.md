# SEED Platform Documentation Index

This directory contains the comprehensive technical documentation for the SEED Agent and MCP Platform.

## 📚 Documentation Suite

### [1. MCP Server Design](1_MCP_SERVER_DESIGN.md)
**The Foundation**: Underlying infrastructure that connects AI to the SEED Emulator.
- FastMCP Architecture
- Tool Registry (Infrastructure, Routing, Docker)
- Runtime State Management

### [2. Agent Architecture](2_AGENT_ARCHITECTURE.md)
**The Intelligence**: How the AI processes requests and executes plans.
- LangGraph State Machine
- Specialized Nodes (Router, Planner, Debugger)
- Agent State Schema

### [3. Skill System](3_SKILL_SYSTEM.md)
**The Capabilities**: The template engine that powers reliable execution.
- 4-Level Hierarchy (Core, Pattern, Scenario, Tutorial)
- YAML Structure
- Jinja2 Rendering Engine

### [4. Runtime Operations](4_RUNTIME_OPERATIONS.md)
**The Manual**: How to configure, run, and test the system.
- Environment Setup (.env)
- CLI Usage
- Testing & E2E Verification workflows

### [5. SeedOps (OPS Mode)](5_SEEDOPS_AGENT.md)
**The Control Plane**: How the agent/CLI operates an already-running network.
- Workspaces / attach strategies
- Inventory + selectors
- YAML playbooks, jobs, artifacts

### [6. Codex CLI Integration](6_CODEX_INTEGRATION.md)
**The Outer Shell**: How to combine Codex CLI with Seed Agent + SeedOps as an operator-grade control plane.
- MCP server wiring via `~/.codex/config.toml`
- Recommended architecture (Codex → Seed Agent → SeedOps)
- Policy / safety design inspired by Codex sandboxing
