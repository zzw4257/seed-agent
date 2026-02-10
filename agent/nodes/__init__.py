"""Agent nodes package."""

# Re-export core nodes from core_nodes.py
from agent.core_nodes import (
    planner_node,
    executor_node,
    verifier_node,
    should_continue,
    parse_tool_call,
)

# New specialized nodes
from .router import router_node, route_by_complexity
from .direct_executor import direct_executor_node
from .skill_executor import skill_executor_node
from .researcher import researcher_node, enhanced_researcher_node
from .debugger import debugger_node, should_continue_after_debug
from .summarizer import summarizer_node, simple_summarizer_node

# Phase 12: Human-in-the-Loop nodes
from .designer import designer_node
from .confirmation import confirmation_gate_node, should_proceed_after_confirmation
from .seedops_designer import seedops_designer_node
from .seedops_planner import seedops_planner_node
from .seedops_executor import seedops_executor_node

__all__ = [
    # Core nodes
    "planner_node",
    "executor_node",
    "verifier_node",
    "should_continue",
    "parse_tool_call",
    # Phase 12: Human-in-the-Loop
    "designer_node",
    "confirmation_gate_node",
    "should_proceed_after_confirmation",
    # New nodes
    "router_node",
    "route_by_complexity",
    "direct_executor_node",
    "skill_executor_node",
    "researcher_node",
    "enhanced_researcher_node",
    "debugger_node",
    "should_continue_after_debug",
    "summarizer_node", 
    "simple_summarizer_node",
    # SeedOps nodes
    "seedops_designer_node",
    "seedops_planner_node",
    "seedops_executor_node",
]
