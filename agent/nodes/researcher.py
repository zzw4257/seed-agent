"""Researcher node for gathering context."""

from typing import Dict, Any
from llm import get_completion


def researcher_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Gather context about existing topology.
    
    Queries the current simulation state to inform planning.
    """
    from mcp_client import get_client
    
    try:
        client = get_client()
        
        # Get current topology summary
        topology = client.call_tool("get_topology_summary", {})
        
        return {
            "context": {
                "topology_summary": topology,
            },
            "has_context": True,
        }
    except Exception as e:
        return {
            "context": {"error": str(e)},
            "has_context": False,
        }


CONTEXT_PROMPT = """Based on the existing topology context, suggest any considerations:

Current Topology:
{topology}

User Request:
{request}

Provide brief recommendations (1-3 lines) or "No conflicts detected" if the request is straightforward.
"""


def enhanced_researcher_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Research with LLM analysis of context."""
    from mcp_client import get_client
    
    try:
        client = get_client()
        topology = client.call_tool("get_topology_summary", {})
        
        # Ask LLM to analyze context
        messages = [
            {"role": "system", "content": "You are a network topology advisor."},
            {"role": "user", "content": CONTEXT_PROMPT.format(
                topology=topology,
                request=state["user_request"]
            )}
        ]
        
        recommendations = get_completion(messages)
        
        return {
            "context": {
                "topology_summary": topology,
                "recommendations": recommendations,
            },
            "has_context": True,
        }
    except Exception as e:
        return {
            "context": {"error": str(e)},
            "has_context": False,
        }
