"""Confirmation gate node for human-in-the-loop workflow.

This node handles the blocking wait for user confirmation
and processes user feedback.
"""

import sys
import os
from typing import Dict, Any

# Import from parent module
from agent.state import WorkflowPhase


def format_design_for_user(design: dict) -> str:
    """Format design document for user display."""
    lines = [
        "=" * 60,
        f"📋 DESIGN DOCUMENT: {design.get('title', 'Untitled')}",
        "=" * 60,
        "",
        f"🎯 Objective: {design.get('objective', 'N/A')}",
        "",
        f"🌐 Topology: {design.get('topology_summary', 'N/A')}",
        "",
        "📝 Planned Steps:",
    ]
    
    for i, step in enumerate(design.get('planned_steps', []), 1):
        lines.append(f"   {i}. {step}")
    
    if design.get('risks_or_notes'):
        lines.append("")
        lines.append("⚠️  Notes/Risks:")
        for note in design.get('risks_or_notes', []):
            lines.append(f"   • {note}")
    
    lines.append("")
    lines.append(f"📦 Estimated containers: {design.get('estimated_containers', 'Unknown')}")
    lines.append("")
    lines.append("=" * 60)
    
    return "\n".join(lines)


def confirmation_gate_node(state: dict) -> Dict[str, Any]:
    """Wait for user confirmation of the design.
    
    This is a BLOCKING node that waits for user input.
    In a real implementation, this would integrate with the
    chat interface to receive user response.
    
    For CLI mode, it reads from stdin.
    """
    design = state.get("design")
    
    if not design:
        return {
            "error_message": "No design to confirm",
            "phase": WorkflowPhase.DESIGNING.value
        }

    # Non-interactive/automation shortcut:
    # - If the caller already set user_confirmed=True, treat as approved.
    # - Or enable via env var SEED_AGENT_AUTO_CONFIRM=1/true/yes.
    auto = str(os.environ.get("SEED_AGENT_AUTO_CONFIRM", "")).strip().lower() in {"1", "true", "yes"}
    if state.get("user_confirmed") or auto:
        return {
            "user_confirmed": True,
            "confirmation_message": "Auto-approved",
            "phase": WorkflowPhase.EXECUTING.value,
            "messages": state["messages"] + [
                {"role": "user", "content": "Design approved (auto). Proceed with execution."}
            ],
        }
    
    # Display design to user
    formatted = format_design_for_user(design)
    print(formatted)
    print("\n请确认此设计 (Confirm this design):")
    print("  [y/yes] - 批准并继续执行 (Approve and proceed)")
    print("  [n/no]  - 拒绝并提供反馈 (Reject with feedback)")
    print("  [q/quit] - 取消操作 (Cancel)")
    print()
    
    try:
        # Blocking read from stdin
        response = input("Your choice: ").strip().lower()
        
        if response in ('y', 'yes', 'ok', 'lgtm', '是', '确认'):
            return {
                "user_confirmed": True,
                "confirmation_message": "Approved",
                "phase": WorkflowPhase.EXECUTING.value,
                "messages": state["messages"] + [
                    {"role": "user", "content": "Design approved. Proceed with execution."}
                ]
            }
        elif response in ('q', 'quit', 'exit', '取消'):
            return {
                "user_confirmed": False,
                "confirmation_message": "Cancelled by user",
                "phase": WorkflowPhase.COMPLETE.value,
                "is_complete": True,
                "error_message": "Operation cancelled by user"
            }
        else:
            # Rejection with feedback
            feedback = response if response not in ('n', 'no', '否') else ""
            if not feedback:
                feedback = input("Please provide feedback for redesign: ").strip()
            
            return {
                "user_confirmed": False,
                "confirmation_message": feedback,
                "phase": WorkflowPhase.DESIGNING.value,
                "messages": state["messages"] + [
                    {"role": "user", "content": f"Design rejected. Feedback: {feedback}"}
                ]
            }
            
    except (EOFError, KeyboardInterrupt):
        # Handle non-interactive mode or Ctrl+C
        return {
            "user_confirmed": False,
            "confirmation_message": "No interactive input available",
            "phase": WorkflowPhase.COMPLETE.value,
            "is_complete": True,
            "error_message": "Confirmation cancelled (no interactive input)"
        }


def should_proceed_after_confirmation(state: dict) -> str:
    """Determine next node after confirmation gate."""
    if state.get("is_complete"):
        return "end"
    elif state.get("user_confirmed"):
        return "planner"  # Proceed to planning/execution
    else:
        return "designer"  # Go back to redesign
