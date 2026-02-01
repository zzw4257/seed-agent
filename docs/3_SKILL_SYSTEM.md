# Skill System Documentation

## 1. Philosophy
The Skill System bridges the gap between **Generic Planning** (LLM hallucination-prone) and **Hardcoded Scripts** (inflexible). It allows the agent to recall "muscle memory" for common network tasks using parameterized templates.

## 2. Skill Hierarchy
Skills are organized into 4 abstraction levels:

### Level 1: Core (`skills/core/`)
Atomic wrappers around MCP tools. Direct 1:1 mapping but with parameter validation.
- **Examples**: `create_as`, `create_node`, `connect_nodes`
- **Use Case**: Building blocks for higher levels.

### Level 2: Patterns (`skills/patterns/`)
Common reusable sub-structures.
- **Examples**: 
  - `stub_as`: A router + host in a new AS.
  - `ix_peering`: Connecting two ASes via an IX.
  - `transit_as`: Multi-router backbone AS.
- **Use Case**: "Add a customer AS to this topology."

### Level 3: Scenarios (`skills/scenarios/`)
Complete lab environments or complex topologies.
- **Examples**:
  - `simple_topology`: 2 ASes peered via IX.
  - `bgp_hijack_lab`: Victim, Attacker, Observer, and valid routes.
- **Use Case**: "Create a BGP hijack demonstration."

### Level 4: Tutorials (`skills/tutorials/`)
Guided, educational workflows with step-by-step explanations (future expansion).

## 3. Template Structure
Skills are defined in **YAML** with **Jinja2** templating.

```yaml
name: stub_as                    # Unique identifier
description: Create a minimal AS # For LLM semantic search
level: pattern                   # Hierarchy level
parameters:                      # Input contract
  - name: asn
    type: int
    required: true
  - name: router_prefix
    type: string
    default: "r"

steps:                           # Execution sequence
  - tool: create_as
    args:
      asn: "{{ asn }}"           # Variable substitution
  
  - tool: create_node
    args:
      name: "{{ router_prefix }}{{ asn }}"
      asn: "{{ asn }}"
      role: "router"
      
  - tool: create_node
    args:
      name: "h{{ asn }}"
      asn: "{{ asn }}"
      role: "host"
      
  # Conditional execution
  - tool: connect_nodes
    condition: "{{ connect_host | default(true) }}"
    args:
      node1_name: "h{{ asn }}"
      node2_name: "{{ router_prefix }}{{ asn }}"
```

## 4. The Rendering Engine (`agent/skills/renderer.py`)
The `SkillRenderer` handles the hydration of templates into executable plans.

### 4.1 Process Flow
1. **Load**: `SkillLoader` reads YAML and verifies schema.
2. **Validate**: Checks that all `required` parameters are provided.
3. **Defaults**: Applies default values for missing optional parameters.
4. **Render**: 
   - Iterates through `steps`.
   - Evaluates Jinja2 expressions (`{{ val }}`).
   - Checks `condition` expressions (if any).
   - Type-casts results (e.g., "100" -> 100).
5. **Output**: Returns a list of `tool(args)` strings for the Executor.

### 4.2 Jinja2 Features
- **Variable Substitution**: `{{ var }}`
- **Filters**: `{{ var | default('foo') }}`
- **Math**: `{{ asn + 1 }}` (Useful for peering IP generation)
- **Logic**: `{% if x %}...{% endif %}` (Supported via expression evaluation)

## 5. Creating New Skills
To add a new capability to the agent:

1. **Identify the Pattern**: What sequence of tools is repeated?
2. **Define Parameters**: What changes between runs? (ASN, Names, Quantities)
3. **Write YAML**: Create file in appropriate `skills/` subdirectory.
4. **Test**: Use `tests/test_skills.py` to verify rendering.

The Router automatically detects new skills on restart and includes them in the prompt.
