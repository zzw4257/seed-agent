#!/usr/bin/env python3
"""
SEED AGENT: INTERACTIVE SESSION (Teacher Mode)
==============================================
A continuous, stateful interaction loop. 
Allows the user to issue multiple sequential requests to the same Agent instance.

Use Case:
1. "Build a topology..." (Agent builds)
2. "Deploy it." (Agent compiles and starts)
3. "Now attack it." (Agent uses dynamic tools)

This proves the Agent isn't just running a script, but understanding context.
"""

import sys
import os
import readline # For better input handling
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown

# Add agent path
sys.path.insert(0, "/home/parallels/seed-agent")

# Import Agent components
from agent.state import create_initial_state, AgentState, WorkflowPhase
from agent.graph import create_agent_graph
from mcp_client.client import get_client

console = Console()

def print_welcome():
    console.print(Panel.fit(
        "[bold cyan]SEED Agent v2.0 - Interactive Session[/bold cyan]\n"
        "This mode maintains state between requests.\n"
        "You can Build -> Deploy -> Attack in a conversation flow.",
        title="🤖 Teacher Mode",
        border_style="cyan"
    ))

def main():
    print_welcome()
    
    # Initialize connection once
    try:
        client = get_client()
        console.print(f"[dim]Connected to MCP. Loaded {len(client.get_tools())} tools.[/dim]")
    except Exception as e:
        console.print(f"[bold red]Failed to connect to MCP Server:[/bold red] {e}")
        return

    # Initialize Graph
    graph = create_agent_graph()
    app = graph.compile()
    
    # Initialize State
    # We start with a dummy request to set up structures, or handle it in loop
    conversation_history = []
    
    # Current internal state of the agent
    current_state = None
    
    step_count = 1
    
    while True:
        try:
            user_input = console.input(f"\n[bold green]User (Step {step_count}) > [/bold green]")
            
            if user_input.lower() in ('quit', 'exit', 'q'):
                console.print("[yellow]Goodbye![/yellow]")
                break
                
            if not user_input.strip():
                continue
            
            step_count += 1
            
            # STATE MANAGEMENT
            if current_state is None:
                # First turn: Create initial state
                current_state = create_initial_state(user_input)
                # Auto-confirm for smoother demo flow, or we can use the confirm gate?
                # Let's use auto-confirm for "Teacher Mode" speed, assumes "Do what I say"
                current_state["user_confirmed"] = True
                
                # If we want to skip design phase for faster ops?
                # The graph entry point is "designer". 
                # If we want to skip to planner for simple commands?
                # Let's stick to standard flow: Designer -> Planner -> Executor
            else:
                # Subsequent turns: RESET flags to trigger re-planning
                # We need to carry over context but reset workflow flags
                current_state["user_request"] = user_input
                current_state["messages"].append({"role": "user", "content": user_input})
                
                # Reset workflow flags to allow new execution
                current_state["is_complete"] = False
                current_state["error_message"] = None
                current_state["plan"] = None
                current_state["plan_steps"] = []
                current_state["current_step_index"] = 0
                current_state["tool_calls"] = [] # Clear previous tool calls from this "task" view? 
                                                 # Or keep them? LangGraph state is usually cumulative.
                                                 # But if we keep them, the prompt might get too long or confuse Planner?
                                                 # For V2 simple mode: Let's clear recent tool calls but maybe keep summary?
                                                 # Let's CLEAR tool calls for the new task to force fresh planning.
                current_state["verification_result"] = None
                
                # We typically re-enter at "designer" or "planner"
                # If we re-invoke the graph, it starts at entry point.
                
            console.print(f"[dim]Agent is thinking...[/dim]")
            
            # RUN AGENT
            # invoke() runs the graph until END
            final_state = app.invoke(current_state)
            
            # Update current state for next turn
            current_state = final_state
            
            # DISPLAY RESULTS
            console.print("\n[bold blue]🤖 Agent Response:[/bold blue]")
            
            # Show tool executions
            if final_state.get("tool_calls"):
                console.print(Panel(
                    "\n".join([f"✓ {tc.tool_name}" for tc in final_state["tool_calls"]]),
                    title="Tools Executed",
                    expand=False
                ))
            
            # Show verification/final output
            if final_state.get("verification_result"):
                console.print(f"\n[green]{final_state['verification_result']}[/green]")
            elif final_state.get("error_message"):
                 console.print(f"\n[red]Error: {final_state['error_message']}[/red]")
            else:
                 console.print("\n[yellow]Task completed (No explicit output).[/yellow]")
                 
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted.[/yellow]")
            break
        except Exception as e:
            console.print(f"\n[bold red]System Error:[/bold red] {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    main()
