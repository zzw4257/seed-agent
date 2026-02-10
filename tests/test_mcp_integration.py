"""Integration tests for MCP client with SEED server."""

import pytest
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.nodes import parse_tool_call


class TestParseToolCall:
    """Tests for parse_tool_call function."""
    
    def test_simple_int_arg(self):
        """Test parsing simple integer argument."""
        name, args = parse_tool_call("create_as(100)")
        assert name == "create_as"
        assert args == {"asn": 100}
    
    def test_multiple_args(self):
        """Test parsing multiple arguments."""
        name, args = parse_tool_call('create_node("r1", 100, "router")')
        assert name == "create_node"
        assert args == {"name": "r1", "asn": 100, "role": "router"}
    
    def test_quoted_strings(self):
        """Test quoted string arguments."""
        name, args = parse_tool_call('create_ix(1, "ix1")')
        assert name == "create_ix"
        assert args == {"asn": 1, "name": "ix1"}
    
    def test_no_args(self):
        """Test tool with no arguments."""
        name, args = parse_tool_call("render_simulation()")
        assert name == "render_simulation"
        assert args == {}
    
    def test_connect_nodes(self):
        """Test connect_nodes parsing."""
        name, args = parse_tool_call('connect_nodes("h100", "r100")')
        assert name == "connect_nodes"
        assert args == {"node1_name": "h100", "node2_name": "r100"}
    
    def test_enable_routing_layers(self):
        """Test enable_routing_layers parsing."""
        name, args = parse_tool_call('enable_routing_layers("Ebgp,Ibgp,Ospf")')
        assert name == "enable_routing_layers"
        assert args == {"layers": "Ebgp,Ibgp,Ospf"}

    def test_dict_literal_args(self):
        """Test parsing dict/list literals (selectors)."""
        name, args = parse_tool_call('ops_exec("ws1", {"role": ["Router"]}, "ip route")')
        assert name == "ops_exec"
        assert args["workspace_id"] == "ws1"
        assert args["selector"] == {"role": ["Router"]}
        assert args["command"] == "ip route"


class TestMCPClientIntegration:
    """Integration tests for DirectMCPClient.
    
    These tests require the SEED emulator packages.
    """
    
    @pytest.fixture
    def client(self):
        """Create and connect MCP client."""
        from mcp_client import DirectMCPClient
        
        # Use absolute path
        server_path = os.path.abspath(
            os.path.join(os.path.dirname(__file__), 
                        "../../seed-email-service/mcp-server")
        )
        
        client = DirectMCPClient(server_path=server_path)
        client.connect()
        client.reset()  # Start fresh
        return client
    
    def test_client_connects(self, client):
        """Test that client can connect and list tools."""
        tools = client.get_tools()
        assert len(tools) > 0
        
        # Check some expected tools exist
        tool_names = [t.name for t in tools]
        assert "create_as" in tool_names
        assert "create_node" in tool_names
        assert "render_simulation" in tool_names
    
    def test_create_as(self, client):
        """Test creating an AS."""
        result = client.call_tool("create_as", {"asn": 999})
        assert "Created AS 999" in result or "already exists" in result
    
    def test_create_node(self, client):
        """Test creating a node."""
        # First create AS
        client.call_tool("create_as", {"asn": 888})
        
        # Then create router
        result = client.call_tool("create_node", {
            "name": "test_router",
            "asn": 888,
            "role": "router"
        })
        assert "Created" in result or "Error" not in result
    
    def test_topology_summary(self, client):
        """Test getting topology summary."""
        # Create minimal topology
        client.call_tool("create_as", {"asn": 777})
        client.call_tool("create_node", {"name": "r777", "asn": 777, "role": "router"})
        
        result = client.call_tool("get_topology_summary", {})
        # Result is JSON with autonomous_systems
        assert "autonomous_systems" in result or "777" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
