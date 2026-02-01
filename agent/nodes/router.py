"""Router node for request classification."""

from typing import Dict, Any, Literal
from llm import get_completion


ROUTER_SYSTEM_PROMPT = """You are a request classifier for SEED Emulator network simulation.

Classify the user request into ONE of these categories:

1. SIMPLE - Single operation or query (e.g., "create AS 100", "what containers are running")
2. PATTERN - Matches a known pattern (e.g., "create a stub AS", "set up IX peering")
3. SCENARIO - Complex multi-step scenario (e.g., "create 3-AS topology", "BGP hijack lab")
4. QUERY - Information request only, no changes (e.g., "show topology", "export diagram")

Also identify if any skill templates might apply:
- stub_as: Create minimal AS with router and host
- transit_as: Create AS with multiple routers
- ix_peering: Set up IX with BGP peering
- bgp_hijack_lab: Complete BGP hijacking scenario
- email_service_lab: Email server deployment

Output ONLY a JSON object:
{
  "complexity": "SIMPLE|PATTERN|SCENARIO|QUERY",
  "skill_match": "skill_name or null",
  "reasoning": "brief explanation"
}
"""


def router_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Classify request and determine execution path.
    
    Returns:
        Updated state with 'complexity' and 'skill_match' fields.
    """
    messages = [
        {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
        {"role": "user", "content": state["user_request"]}
    ]
    
    response = get_completion(messages)
    
    # Parse JSON response
    import json
    try:
        # Extract JSON from response (handle markdown code blocks)
        text = response.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        
        result = json.loads(text)
        complexity = result.get("complexity", "SCENARIO")
        skill_match = result.get("skill_match")
        reasoning = result.get("reasoning", "")
    except (json.JSONDecodeError, IndexError):
        # Default to scenario if parsing fails
        complexity = "SCENARIO"
        skill_match = None
        reasoning = "Failed to parse classification"
    
    return {
        "complexity": complexity,
        "skill_match": skill_match,
        "router_reasoning": reasoning,
    }


def route_by_complexity(state: Dict[str, Any]) -> str:
    """Determine next node based on complexity.
    
    Returns:
        "direct_executor" for SIMPLE/QUERY
        "skill_executor" for PATTERN with skill match
        "planner" for SCENARIO or no skill match
    """
    complexity = state.get("complexity", "SCENARIO")
    skill_match = state.get("skill_match")
    
    if complexity in ("SIMPLE", "QUERY"):
        return "direct_executor"
    elif complexity == "PATTERN" and skill_match:
        return "skill_executor"
    else:
        return "planner"
