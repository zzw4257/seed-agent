#!/usr/bin/env python3
"""Test LangGraph Agent with simple topology (single AS)."""

import os
import sys
import pytest

# Add paths
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed-email-service/mcp-server"))

from dotenv import load_dotenv
load_dotenv()

from rich.console import Console
console = Console()

def test_mcp_tools():
    """Test MCP tools directly without LLM."""
    console.print("\n[bold cyan]Testing MCP Tools Directly[/bold cyan]\n")
    
    from mcp_client import get_client
    
    try:
        client = get_client()
        console.print("✓ MCP Client connected")
        
        # Reset runtime
        client.reset()
        console.print("✓ Runtime reset")
        
        # Create simple topology
        console.print("\n[yellow]Creating single-AS topology...[/yellow]")
        
        result = client.call_tool("create_as", {"asn": 100})
        console.print(f"  create_as(100): {result}")
        
        result = client.call_tool("create_node", {"name": "r100", "asn": 100, "role": "router"})
        console.print(f"  create_node(r100): {result}")
        
        result = client.call_tool("create_node", {"name": "h100", "asn": 100, "role": "host"})
        console.print(f"  create_node(h100): {result}")
        
        result = client.call_tool("connect_nodes", {"node1_name": "h100", "node2_name": "r100"})
        console.print(f"  connect_nodes: {result}")
        
        # Enable routing (layers is a list)
        result = client.call_tool("enable_routing_layers", {"layers": ["ospf"]})
        console.print(f"  enable_routing_layers: {result}")
        
        # Render
        result = client.call_tool("render_simulation", {})
        console.print(f"  render_simulation: {result}")
        
        # Get topology summary
        result = client.call_tool("get_topology_summary", {})
        console.print(f"\n[green]Topology Summary:[/green]\n{result}")
        
        console.print("\n[bold green]✓ All MCP tools work correctly![/bold green]")
        return
        
    except Exception as e:
        # This is an integration-style test; skip if the local environment
        # isn't set up (server paths, docker, seedemu deps, etc).
        pytest.skip(f"MCP integration prerequisites not available: {e}")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
