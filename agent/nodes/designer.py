"""Designer node for creating structured design documents.

This node analyzes the user request and produces a design document
that must be approved before execution proceeds.
"""

import json
import sys
import os
from typing import Dict, Any

# Add parent to path for llm import
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent.state import DesignDocument, WorkflowPhase


def designer_node(state: dict) -> Dict[str, Any]:
    """Create a structured design document from user request.
    
    This is part of the human-in-the-loop workflow. The design
    must be approved by the user before execution proceeds.
    """
    from llm.provider import get_completion
    
    user_request = state["user_request"]
    
    # Build prompt for design generation
    system_prompt = """You are a network simulation architect. 
Given a user request, create a structured design document.

Output a JSON object with these fields:
{
    "title": "Brief title for the simulation",
    "objective": "What this simulation will demonstrate",
    "topology_summary": "High-level description of network structure",
    "planned_steps": ["Step 1: Create AS 100", "Step 2: Create router", ...],
    "risks_or_notes": ["Note about potential issues or assumptions"],
    "estimated_containers": 5
}

Be specific about:
- Which ASes will be created
- Network topology (star, mesh, hierarchical)
- Services to deploy
- BGP peering relationships

Keep planned_steps as high-level actions, not raw tool calls.
"""
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Create a design for: {user_request}"}
    ]
    
    try:
        # get_completion returns string directly
        content = get_completion(messages)
        
        # Try to parse JSON from response
        # Handle markdown code blocks
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]
        
        design_data = json.loads(content.strip())
        
        # Validate required fields
        design = DesignDocument(
            title=design_data.get("title", "Untitled Design"),
            objective=design_data.get("objective", ""),
            topology_summary=design_data.get("topology_summary", ""),
            planned_steps=design_data.get("planned_steps", []),
            risks_or_notes=design_data.get("risks_or_notes", []),
            estimated_containers=design_data.get("estimated_containers", 0)
        )
        
        return {
            "design": design.model_dump(),
            "phase": WorkflowPhase.AWAITING_CONFIRMATION.value,
            "messages": state["messages"] + [
                {"role": "assistant", "content": f"Design created: {design.title}"}
            ]
        }
        
    except Exception as e:
        # Fallback design if LLM parsing fails
        return {
            "design": DesignDocument(
                title="Failed to generate design",
                objective=user_request,
                risks_or_notes=[f"Design generation error: {str(e)}"]
            ).model_dump(),
            "phase": WorkflowPhase.AWAITING_CONFIRMATION.value,
            "error_message": f"Design generation warning: {str(e)}"
        }
