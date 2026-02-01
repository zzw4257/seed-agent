"""LangGraph state machine for SEED Agent.

Phase 12: Human-in-the-Loop Workflow
=====================================
The agent now follows a deliberate workflow:

1. Designer: Analyze request and create design document
2. ConfirmationGate: Wait for user approval
3. Planner: Generate detailed execution steps
4. Executor: Execute tool calls
5. Verifier: Check results
"""

from langgraph.graph import StateGraph, END
from .state import AgentState, WorkflowPhase, create_initial_state
from .nodes import planner_node, executor_node, verifier_node
from .nodes.designer import designer_node
from .nodes.confirmation import confirmation_gate_node, should_proceed_after_confirmation
from .nodes.debugger import debugger_node


def create_agent_graph() -> StateGraph:
    """Create the LangGraph agent graph with human-in-the-loop workflow.
    
    Graph structure:
    
        [START]
           |
           v
        [designer] --> [confirmation_gate]
                             |
              +--------------+---------------+
              |              |               |
              v              v               v
         [designer]     [planner]         [END]
         (rejected)     (approved)      (cancelled)
                            |
                            v
                       [executor] <--> [verifier]
                            |              |
                            v              v
                         [END] <----------+
    """
    # Create graph with AgentState
    graph = StateGraph(AgentState)
    
    # Add nodes
    graph.add_node("designer", designer_node)
    graph.add_node("confirmation_gate", confirmation_gate_node)
    graph.add_node("planner", planner_node)
    graph.add_node("executor", executor_node)
    graph.add_node("verifier", verifier_node)
    graph.add_node("debugger", debugger_node)
    
    # Set entry point - start with design
    graph.set_entry_point("designer")
    
    # Designer -> ConfirmationGate
    graph.add_edge("designer", "confirmation_gate")
    
    # ConfirmationGate -> conditional routing
    graph.add_conditional_edges(
        "confirmation_gate",
        should_proceed_after_confirmation,
        {
            "designer": "designer",   # Rejected, redesign
            "planner": "planner",     # Approved, proceed
            "end": END                # Cancelled
        }
    )
    
    # Planner -> Executor
    graph.add_edge("planner", "executor")
    
    # Executor -> conditional routing
    def executor_routing(state: AgentState) -> str:
        if state.get("is_complete"):
            return "end"
        elif state.get("error_message"):
            return "debugger"     # Route error to debugger!
        elif state["current_step_index"] >= len(state["plan_steps"]):
            return "verifier"
        else:
            return "executor"
    
    graph.add_conditional_edges(
        "executor",
        executor_routing,
        {
            "executor": "executor",
            "verifier": "verifier",
            "debugger": "debugger", # New edge
            "end": END
        }
    )
    
    # Debugger -> Executor (try again with new plan)
    # Or End if failed to fix
    def debugger_routing(state: AgentState) -> str:
        if state.get("is_complete") and state.get("error_message"):
            # Debugger gave up
            return "end" 
        else:
            # Debugger fixed the plan, go back to executing
            return "executor"
            
    graph.add_conditional_edges(
        "debugger",
        debugger_routing,
        {
            "executor": "executor",
            "end": END
        }
    )
    
    # Verifier -> END or back to executor
    graph.add_conditional_edges(
        "verifier",
        lambda s: "end" if s["is_complete"] else "executor",
        {
            "end": END,
            "executor": "executor"
        }
    )
    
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
