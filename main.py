#!/usr/bin/env python3
"""Main entry point for SEED LangGraph Agent."""

import sys
import os
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown

# Load environment variables
load_dotenv()

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent import run_agent, AgentState

console = Console()


def print_state(state: AgentState) -> None:
    """Pretty print the agent state."""
    console.print("\n[bold cyan]═══ Agent Execution Complete ═══[/bold cyan]\n")

    # Routing (if available)
    mode = state.get("mode")
    complexity = state.get("complexity")
    if mode or complexity:
        console.print(f"[dim]Mode={mode or 'N/A'}  Complexity={complexity or 'N/A'}[/dim]")
    
    # Plan
    if state.get("plan"):
        console.print(Panel(state["plan"], title="[bold green]Plan[/bold green]"))
    
    # Tool Calls
    if state.get("tool_calls"):
        console.print("\n[bold yellow]Tool Executions:[/bold yellow]")
        for i, tc in enumerate(state["tool_calls"], 1):
            status = "✓" if tc.success else "✗"
            console.print(f"  {status} {i}. {tc.tool_name}({tc.arguments})")
            if tc.result:
                console.print(f"      → {tc.result[:100]}...")
    
    # Verification
    if state.get("verification_result"):
        console.print(f"\n[bold magenta]Verification:[/bold magenta] {state['verification_result']}")
    
    # Errors
    if state.get("error_message"):
        console.print(f"\n[bold red]Error:[/bold red] {state['error_message']}")

    # Summary (final user-facing output)
    if state.get("summary"):
        console.print()
        console.print(Panel(Markdown(state["summary"]), title="[bold blue]Summary[/bold blue]"))


def main():
    """Main function."""
    if len(sys.argv) < 2:
        console.print("[bold]SEED LangGraph Agent[/bold]")
        console.print("\nUsage: python main.py \"<request>\"")
        console.print("\nExamples:")
        console.print("  python main.py \"Create a 3-AS topology with BGP peering\"")
        console.print("  python main.py \"Set up two networks connected via IX\"")
        return
    
    user_request = " ".join(sys.argv[1:])
    
    console.print(Panel(user_request, title="[bold blue]User Request[/bold blue]"))
    
    console.print("\n[dim]Running agent...[/dim]\n")
    
    try:
        final_state = run_agent(user_request)
        print_state(final_state)
    except Exception as e:
        console.print(f"[bold red]Agent Error:[/bold red] {e}")
        raise


if __name__ == "__main__":
    main()
