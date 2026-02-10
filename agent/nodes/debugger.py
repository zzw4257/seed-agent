"""Debugger node for analyzing errors and planning fixes."""

from typing import Dict, Any
from ..state import AgentState, ToolCall
from llm import get_completion

DEBUGGER_PROMPT = """You are a network automation troubleshooter.
The agent failed to execute a tool. Your job is to analyze the error and provide a fix.

Failed Tool Call: {tool_name}({args})
Error Message: {error}

Context (Last 3 Steps):
{context}

Diagnostic Rules:
- If error is "Node not found", checks if the node exists. If not, propose creating it.
- If error is about missing parameters, checking arguments.
- If error is about invalid types (e.g. string vs int), correct it.
- If error is "Layer not enabled", use enable_routing_layers.
- If the tool doesn't exist, suggest a valid alternative.

Output:
1. Analysis of what went wrong.
2. A list of NEW steps to fix the issue (using standard tool call syntax).

Example:
Analysis: The error indicates node 'router1' does not exist.
Steps:
1. create_node("router1", 100, "router")
2. connect_nodes("router1", "host1")
"""

def debugger_node(state: AgentState) -> Dict[str, Any]:
    """Diagnose execution errors and update plan."""
    
    # Get the failed step
    current_idx = state["current_step_index"] - 1
    if current_idx < 0:
        # Should not happen if triggered by error
        return {"error_message": "Debugger called but no step history found."}
        
    failed_step_str = state["plan_steps"][current_idx]
    
    # Get last error info
    last_tool_call = state["tool_calls"][-1]
    
    # Format prompt
    context_start = max(0, current_idx - 3)
    context_steps = state["plan_steps"][context_start:current_idx]
    context_str = "\n".join([f"- {s}" for s in context_steps])
    
    prompt = DEBUGGER_PROMPT.format(
        tool_name=last_tool_call.tool_name,
        args=last_tool_call.arguments,
        error=state["error_message"],
        context=context_str
    )
    
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": "Please provide a fix."}
    ]
    
    # Get reasoning
    try:
        fix_plan = get_completion(messages)
    except Exception as e:
        return {
            "error_message": f"Debugger requires an LLM to propose fixes. ({e})",
            "is_complete": True,
        }
    
    # Parse new steps
    new_steps = []
    for line in fix_plan.strip().split("\n"):
        line = line.strip()
        if line and line[0].isdigit():
             if "." in line:
                 step = line.split(".", 1)[1].strip()
             else:
                 step = line
             if step:
                 new_steps.append(step)
                 
    if not new_steps:
        # Failed to find a fix
        return {
            "error_message": f"Debugger could not find a fix for: {state['error_message']}",
            "is_complete": True # Give up
        }
        
    # Insert new steps
    # We replace the REST of the plan with these new steps + (maybe) the current failed step reworked?
    # Actually, simpler to just APPEND the new steps to the immediate next slots, 
    # OR replace the current failed step with the fix sequence.
    # Let's replace the failed step (which is at current_idx) with the new sequence.
    
    # Current plan: [0...current_idx(failed)...N]
    # New plan: [0...current_idx-1] + [fix_step1, fix_step2] + [current_idx+1...N]
    # Wait, usually the fix involves re-doing the failed step properly.
    # So we assume the debugger outputs the CORRECTION + the original intent if needed.
    
    prior_steps = state["plan_steps"][:current_idx] # Steps before failure
    remaining_steps = state["plan_steps"][current_idx+1:] # Steps after failure
    
    updated_plan_steps = prior_steps + new_steps + remaining_steps
    
    return {
        "plan_steps": updated_plan_steps,
        "current_step_index": current_idx, # Restart at the first fix step (which is now at current_idx)
        "error_message": None, # Clear error
        "messages": state["messages"] + [
            {"role": "assistant", "content": f"Debugging: {fix_plan}"}
        ]
    }

def should_continue_after_debug(state: AgentState) -> str:
    """Determine flow after debugger running."""
    if state.get("is_complete") and state.get("error_message"):
        # Debugger gave up
        return "end" 
    else:
        # Debugger fixed the plan, go back to executing
        return "executor"
