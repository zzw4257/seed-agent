"""Agent nodes for LangGraph state machine."""

import ast
import json
import re
from typing import Any, Dict, List
from .state import AgentState, ToolCall

from llm import get_completion


# Tool parameter mappings for argument parsing
TOOL_ARG_MAPPINGS = {
    "create_as": ["asn"],
    "create_ix": ["asn", "name"],
    "create_node": ["name", "asn", "role"],
    "connect_nodes": ["node1_name", "node2_name"],  # Fixed: was node1/node2
    "connect_to_ix": ["node_name", "ix_asn"],
    "enable_routing_layers": ["layers"],  
    "configure_direct_peering": ["asn1", "asn2", "relationship"],
    "configure_ix_peering": ["ix_asn", "asn1", "asn2", "relationship"],
    "install_service": ["node_name", "service_type", "params"],
    "render_simulation": [],
    "compile_simulation": ["output_dir"],
    "build_images": [],
    "start_simulation": [],
    "stop_simulation": [],
    "list_containers": [],
    "exec_command": ["container_name", "command"],
    "ping_test": ["source_container", "target", "count"],
    "get_routing_table": ["container_name"],
    "get_bgp_status": ["container_name"],
    "traceroute": ["source_container", "target"],
    "get_topology_summary": [],
    "export_topology": ["format"],
    "get_agent_state": [],
    "discover_running_simulation": [],
    "attach_to_simulation": ["output_dir"],
    "workspace_create": ["name"],
    "workspace_list": [],
    "workspace_attach_compose": ["workspace_id", "output_dir"],
    "workspace_attach_labels": ["workspace_id", "name_regex", "label_prefix"],
    "workspace_refresh": ["workspace_id"],
    "inventory_list_nodes": ["workspace_id", "selector"],
    "inventory_get_node": ["workspace_id", "node_id"],
    "ops_exec": ["workspace_id", "selector", "command"],
    "ops_logs": ["workspace_id", "selector", "tail", "since_seconds"],
    "routing_bgp_summary": ["workspace_id", "selector"],
    "playbook_validate": ["playbook_yaml"],
    "playbook_run": ["workspace_id", "playbook_yaml"],
    "job_get": ["job_id"],
    "job_steps_list": ["job_id", "since_step_id", "limit"],
    "artifacts_list": ["job_id", "limit"],
    "artifact_read": ["artifact_id"],
    "artifact_read_chunk": ["artifact_id", "offset", "max_bytes"],
}



def get_system_prompt() -> str:
    """Generate system prompt dynamically from available tools."""
    from mcp_client import get_client
    
    client = get_client()
    tool_descriptions = client.get_tool_descriptions()
    
    return f"""You are a network topology planning expert for SEED Emulator.

Given a user request, create a step-by-step plan using available MCP tools.

{tool_descriptions}

IMPORTANT RULES:
1. Every AS must have at least one router AND one host connected to it
2. Routers connect ASes to IXes and to each other
3. Hosts connect only to routers within the same AS
4. Always call render_simulation() after creating topology
5. Use string arguments in quotes, integers without quotes
6. For complex arguments (like 'params' in install_service), use JSON string format inside quotes.

Output ONLY a numbered list of steps. Each step should be ONE tool call.
Example for a 2-AS topology with IX peering:
1. create_as(100)
2. create_node("r100", 100, "router")
3. create_node("h100", 100, "host")
4. connect_nodes("h100", "r100")
5. create_as(200)
6. create_node("r200", 200, "router")
7. create_node("h200", 200, "host")
8. connect_nodes("h200", "r200")
9. create_ix(1, "ix1")
10. connect_to_ix("r100", 1)
11. connect_to_ix("r200", 1)
12. enable_routing_layers("Ebgp,Ibgp,Ospf")
13. configure_ix_peering(1, 100, 200, "Peer")
14. render_simulation()
"""

def planner_node(state: AgentState) -> Dict[str, Any]:
    """Plan the execution steps using LLM."""
    user_request = state["user_request"]
    context = state.get("context") or {}

    user_content = user_request
    if isinstance(context, dict):
        topo = context.get("topology_summary")
        recs = context.get("recommendations")
        parts: List[str] = []
        if topo:
            parts.append(f"Existing topology summary:\n{topo}")
        if recs:
            parts.append(f"Context recommendations:\n{recs}")
        if parts:
            parts.append(f"Request:\n{user_request}")
            user_content = "\n\n".join(parts)

    messages = [
        {"role": "system", "content": get_system_prompt()},
        {"role": "user", "content": user_content}
    ]
    
    # Use LiteLLM for completion
    try:
        plan = get_completion(messages)
    except Exception as e:
        return {
            "error_message": f"Planner requires an LLM to generate a multi-step plan. ({e})",
            "is_complete": True,
            "plan": None,
            "plan_steps": [],
            "current_step_index": 0,
        }
    
    # Parse plan into steps
    steps = []
    for line in plan.strip().split("\n"):
        line = line.strip()
        if line and line[0].isdigit():
            # Remove numbering
            if "." in line:
                step = line.split(".", 1)[1].strip()
            else:
                step = line
            if step:
                steps.append(step)
    
    return {
        "plan": plan,
        "plan_steps": steps,
        "current_step_index": 0,
        "messages": state["messages"] + [{"role": "assistant", "content": plan}]
    }


def parse_tool_call(step: str) -> tuple[str, Dict[str, Any]]:
    """Parse a tool call string into name and arguments.
    
    Args:
        step: String like 'create_as(100)' or 'create_node("r1", 100, "router")'
        
    Returns:
        Tuple of (tool_name, arguments_dict)
    """
    # Extract tool name and args string
    match = re.match(r'(\w+)\s*\((.*)\)\s*$', step, re.DOTALL)
    if not match:
        raise ValueError(f"Cannot parse tool call: {step}")
    
    tool_name = match.group(1)
    args_str = match.group(2).strip()
    
    # Parse arguments
    args = {}
    if args_str:
        def _eval_node(node: ast.AST) -> Any:
            try:
                return ast.literal_eval(node)
            except Exception:
                try:
                    return ast.unparse(node)
                except Exception:
                    return str(node)

        # Parse args using Python AST so dict/list literals work (selectors, params, etc).
        pos_vals: List[Any] = []
        kw_vals: Dict[str, Any] = {}
        try:
            expr = ast.parse(f"f({args_str})", mode="eval")
            call = expr.body
            if not isinstance(call, ast.Call):
                raise ValueError("Not a call expression")
            pos_vals = [_eval_node(a) for a in call.args]
            for kw in call.keywords:
                if kw.arg is None:
                    # Unsupported: **kwargs expansion
                    continue
                kw_vals[str(kw.arg)] = _eval_node(kw.value)
        except Exception:
            # Fallback: treat as a single raw string
            pos_vals = [args_str]

        args = dict(kw_vals)

        if tool_name in TOOL_ARG_MAPPINGS:
            arg_names = TOOL_ARG_MAPPINGS[tool_name]
            for i, name in enumerate(arg_names):
                if i < len(pos_vals) and name not in args:
                    args[name] = pos_vals[i]
        else:
            try:
                from mcp_client import get_client

                client = get_client()
                tools_map = {t.name: t for t in client.get_tools()}
                if tool_name in tools_map:
                    info = tools_map[tool_name]
                    param_order = info.param_order or list(info.parameters.keys())
                    for i, name in enumerate(param_order):
                        if i < len(pos_vals) and name not in args:
                            args[name] = pos_vals[i]
                else:
                    for i, val in enumerate(pos_vals):
                        k = f"arg{i}"
                        if k not in args:
                            args[k] = val
            except Exception:
                for i, val in enumerate(pos_vals):
                    k = f"arg{i}"
                    if k not in args:
                        args[k] = val
    
    return tool_name, args


def executor_node(state: AgentState) -> Dict[str, Any]:
    """Execute the current step using the MCP client."""
    from mcp_client import get_client
    
    steps = state["plan_steps"]
    current_idx = state["current_step_index"]
    
    if current_idx >= len(steps):
        return {"is_complete": True}
    
    current_step = steps[current_idx]
    
    try:
        # Parse the tool call
        tool_name, args = parse_tool_call(current_step)
        
        # Get MCP client and execute
        client = get_client()
        result = client.call_tool(tool_name, args)
        
        # Check for errors in result
        success = True
        if isinstance(result, str) and result.startswith("Error"):
            success = False
        else:
            # Some tools (SeedOps) return JSON strings with {"error": "..."}.
            try:
                parsed = json.loads(result)
                if isinstance(parsed, dict) and parsed.get("error"):
                    success = False
            except Exception:
                pass
        
        tool_call = ToolCall(
            tool_name=tool_name,
            arguments=args,
            result=result,
            success=success
        )
        
        return {
            "tool_calls": state["tool_calls"] + [tool_call],
            "last_result": result,
            "current_step_index": current_idx + 1,
            "iteration_count": state["iteration_count"] + 1,
            "error_message": None if success else result
        }
        
    except Exception as e:
        error_msg = f"Failed to execute step '{current_step}': {str(e)}"
        return {
            "error_message": error_msg,
            "current_step_index": current_idx + 1,
            "iteration_count": state["iteration_count"] + 1,
            "tool_calls": state["tool_calls"] + [
                ToolCall(
                    tool_name="unknown",
                    arguments={},
                    result=error_msg,
                    success=False
                )
            ]
        }


def verifier_node(state: AgentState) -> Dict[str, Any]:
    """Verify the execution results."""
    tool_calls = state["tool_calls"]
    errors = [tc for tc in tool_calls if not tc.success]
    
    if errors:
        error_details = "\n".join([f"- {tc.tool_name}: {tc.result}" for tc in errors])
        return {
            "verification_result": f"Failed with {len(errors)} errors:\n{error_details}",
            "is_complete": True  # Stop on errors
        }
    
    if state["current_step_index"] >= len(state["plan_steps"]):
        return {
            "verification_result": "All steps completed successfully",
            "is_complete": True
        }
    
    return {"verification_result": None, "is_complete": False}


def should_continue(state: AgentState) -> str:
    """Determine next node based on state."""
    if state["is_complete"]:
        return "end"
    
    if state.get("error_message"):
        return "verifier"
    
    if state["current_step_index"] < len(state["plan_steps"]):
        return "executor"
    
    return "verifier"
