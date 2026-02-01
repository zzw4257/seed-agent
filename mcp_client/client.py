"""MCP Client for connecting to SEED Emulator MCP Server.

Provides two modes:
1. DirectClient - Imports server.py directly (fastest, for local use)
2. StdioClient - Uses MCP stdio protocol (proper MCP, for remote/isolated use)
"""

import sys
import os
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field


@dataclass
class ToolInfo:
    """Information about an MCP tool."""
    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    required_params: List[str] = field(default_factory=list)
    param_order: List[str] = field(default_factory=list)


class DirectMCPClient:
    """Direct import client - imports SEED server functions directly.
    
    This is the fastest approach for local development where both
    the agent and MCP server are on the same machine.
    """
    
    def __init__(self, server_path: str = None):
        """Initialize direct client.
        
        Args:
            server_path: Path to the mcp-server directory.
        """
        self.server_path = server_path or os.path.abspath(
            os.path.join(os.path.dirname(__file__), 
                        "../../seed-email-service/mcp-server")
        )
        self._tools: Dict[str, callable] = {}
        self._tool_info: Dict[str, ToolInfo] = {}
        self._connected = False
        
    def connect(self) -> None:
        """Connect by importing the server module."""
        # Add paths to sys.path
        if self.server_path not in sys.path:
            sys.path.insert(0, self.server_path)
        
        # Also add parent for seedemu
        parent = os.path.dirname(self.server_path)
        if parent not in sys.path:
            sys.path.insert(0, parent)
            
        # Import the server module
        try:
            import server as seed_server
            self._server_module = seed_server
            
            # --- REVERT: User requested to restore original Client logic ---
            # DYNAMIC DISCOVERY (Commented Out)
            # import asyncio
            # self._mcp_server = seed_server.mcp
            # server_tools = asyncio.run(self._mcp_server.list_tools())
            # [Dynamic logic omitted...]
            
            # ORIGINAL STATIC MAPPING
            static_tools = {
                # Infrastructure
                "create_as": seed_server.create_as,
                "create_ix": seed_server.create_ix,
                "create_node": seed_server.create_node,
                "connect_nodes": seed_server.connect_nodes,
                "connect_to_ix": seed_server.connect_to_ix,
                
                # Routing
                "enable_routing_layers": seed_server.enable_routing_layers,
                "configure_direct_peering": seed_server.configure_direct_peering,
                "configure_ix_peering": seed_server.configure_ix_peering,
                
                # Services
                "install_service": seed_server.install_service,
                "install_email_service": seed_server.install_email_service,
                "list_email_providers": seed_server.list_email_providers,
                
                # Simulation lifecycle
                "render_simulation": seed_server.render_simulation,
                "compile_simulation": seed_server.compile_simulation,
                "build_images": seed_server.build_images,
                "start_simulation": seed_server.start_simulation,
                "stop_simulation": seed_server.stop_simulation,
                
                # Runtime
                "list_containers": seed_server.list_containers,
                "exec_command": seed_server.exec_command,
                "get_logs": seed_server.get_logs,
                "ping_test": seed_server.ping_test,
                "get_routing_table": seed_server.get_routing_table,
                "get_bgp_status": seed_server.get_bgp_status,
                
                # Network config
                "configure_link_properties": seed_server.configure_link_properties,
                "add_static_route": seed_server.add_static_route,
                "get_node_interfaces": seed_server.get_node_interfaces,
                
                # Export
                "export_topology": seed_server.export_topology,
                "export_python_script": seed_server.export_python_script,
                "get_topology_summary": seed_server.get_topology_summary,
                
                # Diagnostic
                "traceroute": seed_server.traceroute,
                "capture_traffic": seed_server.capture_traffic,
                "get_interface_stats": seed_server.get_interface_stats,
                
                # BGP Security
                "bgp_announce_prefix": seed_server.bgp_announce_prefix,
                "get_looking_glass": seed_server.get_looking_glass,
            }
            
            # Initialize tools dict with static map
            self._tools = static_tools.copy()
            
            # Build tool info with INSPECTION
            import inspect
            for name, func in self._tools.items():
                doc = func.__doc__ or ""
                
                # Introspect parameters
                sig = inspect.signature(func)
                params = {}
                required = []
                param_order = []
                
                for param_name, param in sig.parameters.items():
                    param_order.append(param_name)
                    params[param_name] = {
                        "type": str(param.annotation) if param.annotation != inspect.Parameter.empty else "str",
                        "description": "" # We don't have detailed param docs easily for static without parsing docstring
                    }
                    if param.default == inspect.Parameter.empty:
                        required.append(param_name)
                
                self._tool_info[name] = ToolInfo(
                    name=name,
                    description=doc.split("\n")[0] if doc else name,
                    parameters=params,
                    required_params=required,
                    param_order=param_order
                )
            
            # Load Dynamic Tools (Operational capabilities)
            self._discover_dynamic_tools()
            
            print(f"[DirectMCPClient] Connected. Loaded {len(self._tools)} tools ({len(self._tools) - len(static_tools)} dynamic).")
            self._connected = True
            
        except ImportError as e:
            print(f"[DirectMCPClient] Failed to import server: {e}")
            raise

    def _discover_dynamic_tools(self) -> None:
        """Discover tools dynamically from FastMCP server instance."""
        try:
            import asyncio
            # Get the FastMCP instance
            self._mcp_server = self._server_module.mcp
            
            # List tools async
            server_tools = asyncio.run(self._mcp_server.list_tools())
            
            for tool in server_tools:
                # Skip if already loaded statically (prefer static for core)
                if tool.name in self._tools:
                    continue
                    
                # Create wrapper for dynamic call
                # We need to capture tool_name in closure
                def make_wrapper(t_name):
                    def wrapper(**kwargs):
                        return self._call_dynamic_tool(t_name, kwargs)
                    return wrapper
                
                self._tools[tool.name] = make_wrapper(tool.name)
                
                # Extract schema info
                schema = tool.inputSchema or {}
                props = schema.get("properties", {})
                required = schema.get("required", [])
                param_order = list(props.keys())
                
                self._tool_info[tool.name] = ToolInfo(
                    name=tool.name,
                    description=tool.description or tool.name,
                    parameters=props,
                    required_params=required,
                    param_order=param_order
                )
                
        except Exception as e:
            print(f"[DirectMCPClient] Warning: Failed to discover dynamic tools: {e}")

    def _call_dynamic_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """Execute a dynamic tool via FastMCP."""
        import asyncio
        try:
            # FastMCP call_tool returns a list of content (Text/Image)
            # We need to run it in a fresh loop if needed, but usually asyncio.run is fine 
            # as long as we aren't already in a loop.
            # agent logic is typically sync (LangGraph nodes are sync functions in this repo)
            
            result = asyncio.run(self._mcp_server.call_tool(tool_name, arguments=arguments))
            
            # Format result
            output = []
            if hasattr(result, 'content'):
                for item in result.content:
                    if item.type == 'text':
                        output.append(item.text)
                    elif item.type == 'image':
                        output.append("[Image Content]")
                    elif item.type == 'resource':
                         output.append(f"[Resource: {item.resource.uri}]")
            else:
                output.append(str(result))
                
            return "\n".join(output)
            
        except Exception as e:
            return f"Error executing dynamic tool {tool_name}: {e}"

    def get_tools(self) -> List[ToolInfo]:
        """Get list of available tools."""
        return list(self._tool_info.values())
    
        return "\n".join(lines)

    def get_tool_descriptions(self) -> str:
        """Get formatted tool descriptions for LLM prompt."""
        static_tools = []
        dynamic_tools = []
        
        # Sort tools by name for stability
        sorted_tools = sorted(self._tool_info.values(), key=lambda x: x.name)
        
        for info in sorted_tools:
            # Format: - name(arg1, arg2): description
            if hasattr(info, 'param_order') and info.param_order:
                args_sig = ", ".join(info.param_order)
            else:
                args_sig = ", ".join(info.parameters.keys())
            
            # Simple heuristic: Dynamic tools were wrapped and added later,
            # but we didn't flag them. 
            # Better heuristic: Check against the original static set names.
            # Or just separate by "Construction" vs "Operations".
            # For now, let's categorize by prefix/keywords to be smart.
            
            desc_line = f"- {info.name}({args_sig}): {info.description}"
            
            if any(k in info.name for k in ['create_', 'connect_', 'configure_', 'enable_', 'install_', 'render_', 'compile_', 'build_', 'start_simulation']):
                static_tools.append(desc_line)
            else:
                dynamic_tools.append(desc_line)
                
        lines = ["## Construction & Setup Tools"]
        lines.extend(static_tools)
        lines.append("\n## Operations & Analysis Tools")
        lines.extend(dynamic_tools)
            
        return "\n".join(lines)
    
    def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """Call a tool directly.
        
        Args:
            tool_name: Name of the tool.
            arguments: Keyword arguments for the tool.
            
        Returns:
            Tool result as string.
        """
        if not self._connected:
            raise RuntimeError("Not connected. Call connect() first.")
        
        if tool_name not in self._tools:
            return f"Error: Unknown tool '{tool_name}'"
        
        try:
            # Static call
            result = self._tools[tool_name](**arguments)
            return str(result)
        except Exception as e:
            return f"Error calling {tool_name}: {str(e)}"
    
    def reset(self) -> None:
        """Reset the runtime state for a fresh simulation."""
        if self._connected:
            try:
                import runtime
                runtime.runtime.reset()
            except:
                pass


# Singleton client instance
_client: Optional[DirectMCPClient] = None


def get_client() -> DirectMCPClient:
    """Get or create the singleton MCP client."""
    global _client
    if _client is None:
        _client = DirectMCPClient()
        _client.connect()
    return _client


def call_tool(tool_name: str, arguments: Dict[str, Any]) -> str:
    """Convenience function to call a tool."""
    return get_client().call_tool(tool_name, arguments)
