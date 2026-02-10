"""Agent state definitions for LangGraph."""

from typing import TypedDict, List, Optional, Literal
from pydantic import BaseModel, Field
from enum import Enum


class WorkflowPhase(str, Enum):
    """Current phase in the human-in-the-loop workflow."""
    ANALYZING = "analyzing"           # Understanding the request
    DESIGNING = "designing"           # Creating design document
    AWAITING_CONFIRMATION = "awaiting_confirmation"  # Waiting for user approval
    EXECUTING = "executing"           # Running tool calls
    VERIFYING = "verifying"           # Checking results
    DEBUGGING = "debugging"           # Analyzing errors
    COMPLETE = "complete"             # Done


class ToolCall(BaseModel):
    """A single tool call."""
    tool_name: str
    arguments: dict
    result: Optional[str] = None
    success: bool = True


class DesignDocument(BaseModel):
    """Structured design document for user review."""
    title: str = ""
    objective: str = ""
    topology_summary: str = ""
    planned_steps: List[str] = []
    risks_or_notes: List[str] = []
    estimated_containers: int = 0


class AgentState(TypedDict):
    """State for the SEED Agent graph."""
    
    # User input
    user_request: str

    # Routing (Router node)
    mode: str  # "BUILD" | "OPS"
    complexity: str  # "SIMPLE" | "PATTERN" | "SCENARIO" | "QUERY"
    skill_match: Optional[str]
    router_reasoning: Optional[str]
    
    # Workflow phase (human-in-the-loop)
    phase: str  # WorkflowPhase value
    
    # Design (Phase 12: Human-in-the-Loop)
    design: Optional[dict]  # DesignDocument as dict
    user_confirmed: bool    # Whether user approved the design
    confirmation_message: Optional[str]  # User's feedback/message
    
    # Planning
    plan: Optional[str]
    plan_steps: List[str]
    current_step_index: int
    
    # Execution
    tool_calls: List[ToolCall]
    last_result: Optional[str]
    error_message: Optional[str]
    
    # Verification
    verification_result: Optional[str]
    is_complete: bool
    
    # Metadata
    messages: List[dict]
    iteration_count: int

    # Optional context for planning
    context: Optional[dict]
    has_context: bool

    # SeedOps session context (workspace/job tracking)
    seedops: Optional[dict]
    seedops_plan: Optional[dict]

    # Final human-facing summary
    summary: Optional[str]
    stats: Optional[dict]


def create_initial_state(user_request: str) -> AgentState:
    """Create initial agent state from user request."""
    return AgentState(
        user_request=user_request,
        mode="BUILD",
        complexity="SCENARIO",
        skill_match=None,
        router_reasoning=None,
        phase=WorkflowPhase.ANALYZING.value,
        design=None,
        user_confirmed=False,
        confirmation_message=None,
        plan=None,
        plan_steps=[],
        current_step_index=0,
        tool_calls=[],
        last_result=None,
        error_message=None,
        verification_result=None,
        is_complete=False,
        messages=[{"role": "user", "content": user_request}],
        iteration_count=0,
        context=None,
        has_context=False,
        seedops={},
        seedops_plan=None,
        summary=None,
        stats=None,
    )
