"""Tests for SEED LangGraph Agent."""

import pytest
from agent.state import create_initial_state, AgentState, ToolCall
from agent.nodes import planner_node, executor_node, verifier_node, should_continue


class TestAgentState:
    """Tests for agent state."""
    
    def test_create_initial_state(self):
        """Test initial state creation."""
        state = create_initial_state("Create a network")
        
        assert state["user_request"] == "Create a network"
        assert state["plan"] is None
        assert state["plan_steps"] == []
        assert state["current_step_index"] == 0
        assert state["tool_calls"] == []
        assert state["is_complete"] is False
        assert len(state["messages"]) == 1
        assert state["messages"][0]["role"] == "user"


class TestToolCall:
    """Tests for ToolCall model."""
    
    def test_tool_call_creation(self):
        """Test creating a tool call."""
        tc = ToolCall(
            tool_name="create_as",
            arguments={"asn": 100},
            result="Created AS 100",
            success=True
        )
        
        assert tc.tool_name == "create_as"
        assert tc.arguments == {"asn": 100}
        assert tc.success is True


class TestShouldContinue:
    """Tests for should_continue routing."""
    
    def test_complete_returns_end(self):
        """Test that complete state returns 'end'."""
        state = create_initial_state("test")
        state["is_complete"] = True
        
        result = should_continue(state)
        assert result == "end"
    
    def test_error_goes_to_verifier(self):
        """Test that error state goes to verifier."""
        state = create_initial_state("test")
        state["error_message"] = "Some error"
        state["is_complete"] = False
        
        result = should_continue(state)
        assert result == "verifier"
    
    def test_pending_steps_continues_executor(self):
        """Test that pending steps continue to executor."""
        state = create_initial_state("test")
        state["plan_steps"] = ["step1", "step2"]
        state["current_step_index"] = 0
        state["is_complete"] = False
        
        result = should_continue(state)
        assert result == "executor"


class TestVerifierNode:
    """Tests for verifier node."""
    
    def test_all_success(self):
        """Test verifier with all successful calls."""
        state = create_initial_state("test")
        state["plan_steps"] = ["step1"]
        state["current_step_index"] = 1
        state["tool_calls"] = [
            ToolCall(tool_name="create_as", arguments={}, success=True)
        ]
        
        result = verifier_node(state)
        assert result["is_complete"] is True
        assert "successfully" in result["verification_result"]
    
    def test_with_failures(self):
        """Test verifier with failed calls."""
        state = create_initial_state("test")
        state["plan_steps"] = ["step1"]
        state["current_step_index"] = 1
        state["tool_calls"] = [
            ToolCall(tool_name="create_as", arguments={}, success=False, result="Error")
        ]
        
        result = verifier_node(state)
        # Verifier now stops execution on errors
        assert result["is_complete"] is True
        assert "Failed" in result["verification_result"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
