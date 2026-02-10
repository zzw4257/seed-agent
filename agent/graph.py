"""LangGraph state machine for SEED Agent.

This graph supports two modes:
- BUILD: create/compile/start a topology (SeedEmu construction tools)
- OPS: operate an already-running network (SeedOps workspaces/inventory/batch ops)

Routing strategy:
- Router classifies the request into (mode, complexity, skill_match)
- BUILD:
  - SIMPLE/QUERY  -> direct_executor -> executor -> verifier -> summarizer
  - PATTERN       -> skill_executor  -> executor -> verifier -> summarizer
  - SCENARIO      -> designer -> confirmation_gate -> researcher -> planner -> executor -> verifier -> summarizer
- OPS:
  - seedops_designer -> confirmation_gate -> seedops_planner -> seedops_executor -> summarizer
"""

from langgraph.graph import StateGraph, END

from .state import AgentState, WorkflowPhase, create_initial_state
from .nodes import (
    router_node,
    route_by_complexity,
    direct_executor_node,
    skill_executor_node,
    designer_node,
    seedops_designer_node,
    confirmation_gate_node,
    researcher_node,
    planner_node,
    seedops_planner_node,
    executor_node,
    seedops_executor_node,
    verifier_node,
    debugger_node,
    simple_summarizer_node,
)


def create_agent_graph() -> StateGraph:
    """Create the LangGraph agent graph (BUILD + OPS)."""
    graph = StateGraph(AgentState)

    # --- Nodes ---
    graph.add_node("router", router_node)
    graph.add_node("direct_executor", direct_executor_node)
    graph.add_node("skill_executor", skill_executor_node)

    graph.add_node("designer", designer_node)
    graph.add_node("seedops_designer", seedops_designer_node)
    graph.add_node("confirmation_gate", confirmation_gate_node)

    graph.add_node("researcher", researcher_node)
    graph.add_node("planner", planner_node)
    graph.add_node("executor", executor_node)
    graph.add_node("verifier", verifier_node)
    graph.add_node("debugger", debugger_node)

    graph.add_node("seedops_planner", seedops_planner_node)
    graph.add_node("seedops_executor", seedops_executor_node)

    graph.add_node("summarizer", simple_summarizer_node)

    # --- Entry point ---
    graph.set_entry_point("router")

    # Router -> next path
    graph.add_conditional_edges(
        "router",
        route_by_complexity,
        {
            "direct_executor": "direct_executor",
            "skill_executor": "skill_executor",
            "designer": "designer",
            "seedops_designer": "seedops_designer",
        },
    )

    # Direct/Skill -> Executor (or early terminate on errors)
    def after_short_executor(state: AgentState) -> str:
        if state.get("is_complete") or state.get("error_message"):
            return "summarizer"
        if not (state.get("plan_steps") or []):
            return "summarizer"
        return "executor"

    graph.add_conditional_edges(
        "direct_executor",
        after_short_executor,
        {"executor": "executor", "summarizer": "summarizer"},
    )
    graph.add_conditional_edges(
        "skill_executor",
        after_short_executor,
        {"executor": "executor", "summarizer": "summarizer"},
    )

    # Designers -> Confirmation gate
    graph.add_edge("designer", "confirmation_gate")
    graph.add_edge("seedops_designer", "confirmation_gate")

    # Confirmation gate -> conditional (approved/rejected/cancel)
    def after_confirmation(state: AgentState) -> str:
        if state.get("is_complete"):
            return "end"
        if state.get("user_confirmed"):
            return "seedops_planner" if str(state.get("mode", "BUILD")).upper() == "OPS" else "researcher"
        # Rejected (redesign)
        return "seedops_designer" if str(state.get("mode", "BUILD")).upper() == "OPS" else "designer"

    graph.add_conditional_edges(
        "confirmation_gate",
        after_confirmation,
        {
            "designer": "designer",
            "seedops_designer": "seedops_designer",
            "researcher": "researcher",
            "seedops_planner": "seedops_planner",
            "end": END,
        },
    )

    # Research -> Planner (BUILD)
    graph.add_edge("researcher", "planner")
    graph.add_conditional_edges(
        "planner",
        after_short_executor,
        {"executor": "executor", "summarizer": "summarizer"},
    )

    # SeedOps path
    graph.add_edge("seedops_planner", "seedops_executor")
    graph.add_edge("seedops_executor", "summarizer")

    # Executor -> conditional routing (BUILD)
    def executor_routing(state: AgentState) -> str:
        if state.get("error_message"):
            return "debugger"
        if state.get("current_step_index", 0) >= len(state.get("plan_steps", []) or []):
            return "verifier"
        return "executor"

    graph.add_conditional_edges(
        "executor",
        executor_routing,
        {
            "executor": "executor",
            "verifier": "verifier",
            "debugger": "debugger",
        },
    )

    # Debugger -> retry or give up
    def debugger_routing(state: AgentState) -> str:
        if state.get("is_complete") and state.get("error_message"):
            return "summarizer"
        return "executor"

    graph.add_conditional_edges(
        "debugger",
        debugger_routing,
        {
            "executor": "executor",
            "summarizer": "summarizer",
        },
    )

    # Verifier -> summarizer or back to executor
    graph.add_conditional_edges(
        "verifier",
        lambda s: "summarizer" if s.get("is_complete") else "executor",
        {"summarizer": "summarizer", "executor": "executor"},
    )

    # Summarizer -> END
    graph.add_edge("summarizer", END)

    return graph


def run_agent(user_request: str) -> AgentState:
    """Run the agent with a user request (with human confirmation).
    
    Args:
        user_request: Natural language request for network topology.
        
    Returns:
        Final agent state after execution.
    """
    graph = create_agent_graph()
    app = graph.compile()
    
    initial_state = create_initial_state(user_request)
    
    # Run the graph
    final_state = app.invoke(initial_state)
    
    return final_state


def run_agent_with_auto_confirm(user_request: str) -> AgentState:
    """Run agent without user confirmation (for testing).
    
    Automatically approves the design and proceeds with execution.
    This skips the Designer and ConfirmationGate nodes.
    """
    # Create state with pre-approved flag
    initial_state = create_initial_state(user_request)
    initial_state["user_confirmed"] = True
    initial_state["phase"] = WorkflowPhase.EXECUTING.value
    
    # Use a simpler graph without confirmation gate
    graph = StateGraph(AgentState)
    graph.add_node("planner", planner_node)
    graph.add_node("executor", executor_node)
    graph.add_node("verifier", verifier_node)
    
    graph.set_entry_point("planner")
    graph.add_edge("planner", "executor")
    
    def executor_routing(state: AgentState) -> str:
        if state.get("is_complete"):
            return "end"
        elif state["current_step_index"] >= len(state.get("plan_steps", [])):
            return "verifier"
        else:
            return "executor"
    
    graph.add_conditional_edges(
        "executor",
        executor_routing,
        {"executor": "executor", "verifier": "verifier", "end": END}
    )
    
    graph.add_conditional_edges(
        "verifier",
        lambda s: "end" if s["is_complete"] else "executor",
        {"end": END, "executor": "executor"}
    )
    
    app = graph.compile()
    return app.invoke(initial_state)
