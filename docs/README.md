# Seed-Agent Documentation Index

This directory is the primary documentation hub for `seed-agent`.

---

## Reading paths

### Path A: First-time setup (recommended)

1. `../README.md` (repo entry + quick start)
2. [4. Runtime Operations](4_RUNTIME_OPERATIONS.md)
3. [5. SeedOps OPS Guide](5_SEEDOPS_AGENT.md)
4. [6. Codex Integration](6_CODEX_INTEGRATION.md)

### Path B: Architecture deep dive

1. [1. MCP Server Design](1_MCP_SERVER_DESIGN.md)
2. [2. Agent Architecture](2_AGENT_ARCHITECTURE.md)
3. [3. Skill System](3_SKILL_SYSTEM.md)

---

## Document map

### [1. MCP Server Design](1_MCP_SERVER_DESIGN.md)
Scope:

- FastMCP architecture and server interfaces
- tool registry patterns
- runtime state management

### [2. Agent Architecture](2_AGENT_ARCHITECTURE.md)
Scope:

- LangGraph state machine
- router/planner/executor/debugger roles
- agent state schema and flow boundaries

### [3. Skill System](3_SKILL_SYSTEM.md)
Scope:

- skill hierarchy and YAML structure
- rendering pipeline and reusable templates
- scenario/pattern packaging strategy

### [4. Runtime Operations](4_RUNTIME_OPERATIONS.md)
Scope:

- environment and launch patterns
- CLI and MCP usage
- test/e2e verification playbook

### [5. SeedOps (OPS Mode)](5_SEEDOPS_AGENT.md)
Scope:

- workspace attach strategy
- selectors, batch operations
- playbooks/jobs/artifacts lifecycle

### [6. Codex CLI Integration](6_CODEX_INTEGRATION.md)
Scope:

- project-scoped `seed-codex` integration
- `Codex -> SeedAgent -> SeedOps` closed loop
- policy/safety defaults and operating guardrails

---

## Cross-repo references

- SeedOps server manual: `../../seed-email-service/docs/user_manual/mcp_seedops.md`
- seed-email-service repo entry: `../../seed-email-service/README.md`
