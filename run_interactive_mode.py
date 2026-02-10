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

Notes:
- The agent supports two modes: BUILD (topology) and OPS/SeedOps (operate running networks)
- Use `SEED_AGENT_AUTO_CONFIRM=1` to skip the confirmation gate
- If LLM credentials are not configured, prefer direct tool calls like `workspace_list()`
"""

import atexit
import sys
import os
import readline # For better input handling
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.table import Table

# Add agent path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Import Agent components
from agent.state import create_initial_state, AgentState
from agent.graph import create_agent_graph
from mcp_client.client import get_client
from mcp_client.seedops_api import SeedOpsAPI, SeedOpsError

console = Console()

def print_welcome():
    console.print(Panel.fit(
        "[bold cyan]SEED Agent v2.0 - Interactive Session[/bold cyan]\n"
        "This mode maintains state between requests.\n"
        "You can Build -> Deploy -> Attack in a conversation flow.",
        title="🤖 Teacher Mode",
        border_style="cyan"
    ))

def _print_help() -> None:
    console.print(Panel.fit(
        "\n".join(
            [
                "Commands:",
                "  :help            Show this help",
                "  :quit            Exit",
                "  :tools [filter]  List MCP tools (optional substring filter)",
                "  :seedops ws      List SeedOps workspaces (requires server SeedOps tools)",
                "  :auto on|off     Toggle auto-confirm (default from SEED_AGENT_AUTO_CONFIRM)",
                "",
                "Tips:",
                "  - You can input an explicit tool call directly, e.g. `workspace_list()`.",
                "  - For non-interactive runs, set `SEED_AGENT_AUTO_CONFIRM=1`.",
            ]
        ),
        title="Help",
        border_style="cyan",
    ))

def _print_tools(client, filt: str = "") -> None:
    tools = client.get_tools()
    names = sorted([t.name for t in tools])
    if filt:
        names = [n for n in names if filt in n]
    table = Table(title=f"MCP Tools ({len(names)})", show_header=False)
    table.add_column("name", style="cyan")
    for n in names[:400]:
        table.add_row(n)
    if len(names) > 400:
        table.add_row(f"... ({len(names) - 400} more)")
    console.print(table)

def _print_seedops_workspaces() -> None:
    api = SeedOpsAPI()
    res = api.workspace_list()
    rows = res.get("workspaces", []) or []
    table = Table(title=f"SeedOps Workspaces ({len(rows)})", show_header=True)
    table.add_column("name", style="cyan")
    table.add_column("workspace_id", style="white")
    table.add_column("attach_type", style="white")
    for w in rows:
        if not isinstance(w, dict):
            continue
        table.add_row(str(w.get("name")), str(w.get("workspace_id")), str(w.get("attach_type")))
    console.print(table)

def main():
    print_welcome()

    auto_confirm = str(os.environ.get("SEED_AGENT_AUTO_CONFIRM", "")).strip().lower() in {"1", "true", "yes"}
    
    # Initialize connection once
    try:
        client = get_client()
        console.print(f"[dim]Connected to MCP. Loaded {len(client.get_tools())} tools.[/dim]")
    except Exception as e:
        console.print(f"[bold red]Failed to connect to MCP Server:[/bold red] {e}")
        return

    def _cleanup():
        try:
            if hasattr(client, "close"):
                client.close()
        except Exception:
            pass

    atexit.register(_cleanup)

    if not (os.getenv("OPENAI_API_KEY") or os.getenv("MIMO_API_KEY")):
        console.print("[yellow]Warning: No LLM API key found. Natural-language planning may fail; prefer direct tool calls.[/yellow]")

    # Initialize Graph
    graph = create_agent_graph()
    app = graph.compile()
    
    # Initialize State
    # Current internal state of the agent
    current_state = None
    
    step_count = 1
    
    while True:
        try:
            user_input = console.input(f"\n[bold green]User (Step {step_count}) > [/bold green]")
            
            if user_input.strip().lower() in ('quit', 'exit', 'q', ':quit'):
                console.print("[yellow]Goodbye![/yellow]")
                break

            if user_input.strip().lower() in (':help', 'help'):
                _print_help()
                continue

            if user_input.strip().lower().startswith(":tools"):
                parts = user_input.strip().split(maxsplit=1)
                filt = parts[1].strip() if len(parts) > 1 else ""
                _print_tools(client, filt=filt)
                continue

            if user_input.strip().lower().startswith(":auto"):
                parts = user_input.strip().split(maxsplit=1)
                if len(parts) == 1:
                    console.print(f"[dim]Auto-confirm is {'ON' if auto_confirm else 'OFF'}[/dim]")
                    continue
                val = parts[1].strip().lower()
                if val in {"1", "true", "yes", "on"}:
                    auto_confirm = True
                    console.print("[green]Auto-confirm enabled.[/green]")
                    continue
                if val in {"0", "false", "no", "off"}:
                    auto_confirm = False
                    console.print("[yellow]Auto-confirm disabled.[/yellow]")
                    continue
                console.print("[red]Usage: :auto on|off[/red]")
                continue

            if user_input.strip().lower() in (":seedops ws", ":seedops workspace", ":seedops workspaces"):
                try:
                    _print_seedops_workspaces()
                except SeedOpsError as e:
                    console.print(f"[red]SeedOps error: {e}[/red]")
                except Exception as e:
                    console.print(f"[red]SeedOps call failed: {e}[/red]")
                continue
                
            if not user_input.strip():
                continue
            
            step_count += 1
            
            # STATE MANAGEMENT
            if current_state is None:
                # First turn: Create initial state
                current_state = create_initial_state(user_input)
                current_state["user_confirmed"] = bool(auto_confirm)
                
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
                current_state["user_confirmed"] = bool(auto_confirm)
                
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

            # Show routing decision (BUILD vs OPS)
            mode = final_state.get("mode")
            complexity = final_state.get("complexity")
            if mode or complexity:
                console.print(f"[dim]Mode={mode or 'N/A'}  Complexity={complexity or 'N/A'}[/dim]")
            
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

            if final_state.get("summary"):
                console.print()
                console.print(Panel(Markdown(final_state["summary"]), title="Summary", border_style="blue"))
                 
        except KeyboardInterrupt:
            console.print("\n[yellow]Interrupted.[/yellow]")
            break
        except Exception as e:
            console.print(f"\n[bold red]System Error:[/bold red] {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    main()
