"""Agent nodes for LangGraph state machine."""

import os
import json
import re
from typing import Dict, Any, List, Tuple
from .state import AgentState, ToolCall

# Import LiteLLM provider
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from llm import get_completion


# Tool parameter mappings for argument parsing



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
    messages = [
        {"role": "system", "content": get_system_prompt()},
        {"role": "user", "content": state["user_request"]}
    ]
    
    # Use LiteLLM for completion
    plan = get_completion(messages)
    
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
        # Split by comma, but respect quoted strings
        arg_parts = []
        current = ""
        in_quotes = False
        quote_char = None
        
        for char in args_str:
            if char in ('"', "'") and not in_quotes:
                in_quotes = True
                quote_char = char
                current += char
            elif char == quote_char and in_quotes:
                in_quotes = False
                quote_char = None
                current += char
            elif char == ',' and not in_quotes:
                arg_parts.append(current.strip())
                current = ""
            else:
                current += char
        
        if current.strip():
            arg_parts.append(current.strip())
        
        # Parse arguments
        from mcp_client import get_client
        client = get_client()
        # Create map of tool_name -> info
        tools_map = {t.name: t for t in client.get_tools()}
        
        if tool_name in tools_map:
            # Use dynamic schema
            info = tools_map[tool_name]
            param_order = info.param_order or list(info.parameters.keys())
            
            for i, name in enumerate(param_order):
                if i < len(arg_parts):
                    val = arg_parts[i].strip().strip('"\'')
                    # Try to convert to int if expected (simplified) or generic guess
                    try:
                        val = int(val)
                    except ValueError:
                        pass
                    args[name] = val
        elif tool_name in TOOL_ARG_MAPPINGS:
            # Fallback to manual map (if client dynamic loading failed for some reason)
            arg_names = TOOL_ARG_MAPPINGS[tool_name]
            for i, name in enumerate(arg_names):
                if i < len(arg_parts):
                    val = arg_parts[i].strip().strip('"\'')
                    try:
                        val = int(val)
                    except ValueError:
                        pass
                    args[name] = val
        else:
            # Unknown tool - use positional
            for i, part in enumerate(arg_parts):
                val = part.strip().strip('"\'')
                try:
                    val = int(val)
                except ValueError:
                    pass
                args[f"arg{i}"] = val
    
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
        success = not result.startswith("Error")
        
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
