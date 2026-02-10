# SEED Agent Architecture

## 1. Overview
The Agent is built on **LangGraph**, a state-machine framework that allows for cyclic, self-correcting workflows. It is designed to be **model-agnostic** (via LiteLLM) and **grounded** (via MCP tools).

## 2. State Machine Graph
The agent execution follows a structured graph defined in `agent/graph.py`.

```mermaid
graph TD
    START --> Router
    Router -->|BUILD + SIMPLE/QUERY| Direct[Direct Executor]
    Router -->|BUILD + PATTERN| Skill[Skill Executor]
    Router -->|BUILD + SCENARIO| Designer[Designer]
    Router -->|OPS| OpsDesigner[SeedOps Designer]

    Designer --> Confirm[Confirmation Gate]
    OpsDesigner --> Confirm

    Confirm -->|Approved (BUILD)| Researcher
    Researcher --> Planner
    Planner --> ExecNode[Executor]

    Confirm -->|Approved (OPS)| OpsPlanner[SeedOps Planner]
    OpsPlanner --> OpsExec[SeedOps Executor]

    Direct --> ExecNode
    Skill --> ExecNode

    ExecNode --> Verifier
    Verifier -->|Complete| Summarizer
    Verifier -->|More steps| ExecNode

    ExecNode -->|Error| Debugger
    Debugger -->|Retry| ExecNode
    Debugger -->|Abort| Summarizer

    OpsExec --> Summarizer
    Summarizer --> END
```

## 3. Agent State Schema
Defined in `agent/state.py`.
```python
class AgentState(TypedDict):
    user_request: str           # Original input
    mode: str                  # BUILD | OPS
    complexity: str            # SIMPLE | PATTERN | SCENARIO | QUERY
    skill_match: Optional[str] # Skill template name (PATTERN)
    plan: Optional[str]         # Text plan from LLM
    plan_steps: List[str]       # Parsed ["tool(arg)", ...]
    current_step_index: int     # Execution pointer
    tool_calls: List[ToolCall]  # Execution history
    seedops: dict               # OPS session context (workspace/job ids)
    seedops_plan: dict          # OPS structured plan (JSON + YAML playbook)
    messages: List[dict]        # Chat context window
    is_complete: bool           # Termination flag
    verification_result: str    # Final check status
    summary: str                # Final user-facing report (markdown)
```

## 4. Node Components

### 4.1 Router (`agent/nodes/router.py`)
**Purpose**: Determine the complexity of the request to optimize cost/latency.
- **Input**: User Request.
- **Logic**: LLM Classification into:
  - `mode`: `BUILD` vs `OPS`
  - `complexity`: `SIMPLE|PATTERN|SCENARIO|QUERY`
  - optional `skill_match` for YAML skill templates
- **Output**: Next node direction (`direct_executor`, `skill_executor`, `designer`, `seedops_designer`).
- **Robustness**:
  - If the user input is already an explicit tool call (e.g. `workspace_list()`), Router bypasses the LLM and routes to `direct_executor`.
  - If the classifier fails or returns invalid JSON, Router falls back to keyword-based heuristics (prefer OPS when unsure).

### 4.2 Researcher (`agent/nodes/researcher.py`)
**Purpose**: Gather context before making a plan.
- **Action**: Calls `get_topology_summary` via MCP.
- **Reasoning**: Checks for ASN collisions or existing infrastructure to extend.
- **Prompt**: "Based on existing topology {context}, suggest considerations..."

### 4.3 Planner (`agent/core_nodes.py`)
**Purpose**: Decompose complex intent into executable steps.
- **Logic**: Uses a Chain-of-Thought prompt with available tools.
- **Skill Integration**: Checks `agent/skills/` for relevant templates (e.g., `bgp_hijack_lab`) to instantiate instead of raw planning.

### 4.4 Executor (`agent/core_nodes.py`)
**Purpose**: Safe tool execution.
- **Mechanism (Hybrid Client)**:
  1. **Static Core**: Infrastructure tools (`create_*`) are hardcoded for speed and stability.
  2. **Dynamic Operations**: Operational tools (`attack_*`, `measure_*`) are discovered at runtime from the Server.
  3. **Categorized Context**: The Planner receives tools split into "Construction" and "Operations" to prevent hallucination.
  4. **Execution**:
     - Parses `tool(args)`.
     - Maps args using dynamic schema.
     - Invokes MCP Client (Direct or Async wrapper).

### 4.5 Verifier (`agent/core_nodes.py`)
**Purpose**: Quality assurance.
- **Logic**: Scans `tool_calls` for `success=False`.
- **Outcome**: If errors found -> Route to `Debugger`. If clean -> Route to `Summarizer`.

### 4.6 Debugger (`agent/nodes/debugger.py`)
**Purpose**: Self-healing.
- **Input**: Failed tool call + Error message + Context.
- **Action**: LLM suggests fix (e.g., "AS 150 must be created before creating router r150").
- **Output**: Prepend fix steps to `plan_steps`, reset pointer, retry.

### 4.7 Summarizer (`agent/nodes/summarizer.py`)
**Purpose**: User facing reporting.
- **Action**: Aggregates execution log into a concise markdown report.
- **Stats**: Total operations, Success/Fail count.

### 4.8 SeedOps nodes (`agent/nodes/seedops_*.py`)
**Purpose**: Operate an already-running network via SeedOps tools.
- **SeedOps Designer**: Produces an ops design for human approval (workspace attach strategy, selectors, checks).
- **SeedOps Planner**: Produces a structured JSON plan containing a YAML playbook.
- **SeedOps Executor**: Ensures workspace exists/attached, runs playbook as a job, follows status, optionally downloads artifacts.

## 5. Skill Engine Integration
Instead of relying solely on LLM hallucination for complex topologies, the agent uses verified **YAML Templates**.

- **Loader** (`agent/skills/loader.py`): Indexed by level (Core/Pattern/Scenario).
- **Renderer** (`agent/skills/renderer.py`): Jinja2 substitution (`{{ asn }}`).
- **Execution**: Rendered steps are injected into `plan_steps` for the standard Executor.

## 6. Model Agnostic Logic (`llm/provider.py`)
- **LiteLLM**: Unified interface for OpenAI, Gemini, Claude, and local models (MIMO).
- **Configuration**: `get_completion()` handles API keys, base URLs, and format standardization.
