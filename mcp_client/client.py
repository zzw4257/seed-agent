"""MCP clients for connecting to the SEED Emulator MCP Server.

Supported modes:
1. DirectMCPClient: imports `server.py` directly (fastest, local-only)
2. StreamableHttpMCPClient: connects via MCP Streamable-HTTP + Bearer token (remote-friendly)
"""

import asyncio
import os
import sys
import threading
import importlib.util
from urllib import error as urllib_error
from urllib import request as urllib_request
from pathlib import Path
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field


_DIRECT_STATIC_PREFERRED_TOOLS = {
    "create_as",
    "create_ix",
    "create_node",
    "connect_nodes",
    "connect_to_ix",
    "enable_routing_layers",
    "configure_direct_peering",
    "configure_ix_peering",
    "install_service",
    "install_email_service",
    "list_email_providers",
    "render_simulation",
    "compile_simulation",
    "build_images",
    "start_simulation",
    "stop_simulation",
    "export_topology",
    "export_python_script",
    "get_topology_summary",
}


@dataclass
class ToolInfo:
    """Information about an MCP tool."""
    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    required_params: List[str] = field(default_factory=list)
    param_order: List[str] = field(default_factory=list)


def _format_exc(exc: Exception) -> str:
    """Return a readable exception message even when str(exc) is empty."""
    msg = str(exc).strip()
    if msg:
        return msg
    return repr(exc)


def _probe_http_auth(url: str, token: str, *, timeout_seconds: float = 2.0) -> tuple[Optional[int], str]:
    """Probe MCP HTTP auth with a simple GET.

    FastMCP endpoints often return 400/406 for a valid token without a full
    session handshake, while invalid tokens return 401. That is enough to turn
    opaque CancelledError failures into actionable auth diagnostics.
    """
    if not url:
        return None, ""

    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib_request.Request(url, headers=headers, method="GET")
    try:
        with urllib_request.urlopen(req, timeout=timeout_seconds) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return getattr(resp, "status", 200), body[:240]
    except urllib_error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return exc.code, body[:240]
    except Exception as exc:
        return None, _format_exc(exc)


def _explain_http_mcp_failure(url: str, token: str, exc: Exception, *, phase: str) -> str:
    """Add auth/session hints to opaque MCP transport failures."""
    message = _format_exc(exc)
    status_code, probe_detail = _probe_http_auth(url, token)
    if status_code == 401:
        return (
            f"{message}; probable invalid bearer token for {url} during {phase} "
            f"(auth probe returned HTTP 401 Unauthorized)"
        )
    if status_code in {400, 406}:
        return (
            f"{message}; MCP auth probe reached {url} during {phase} "
            f"(HTTP {status_code}), so the token was accepted and the failure is inside session setup/call flow"
        )
    if probe_detail:
        return f"{message}; auth probe detail during {phase}: {probe_detail}"
    return message


def _transport_noise_hint(tool_name: str, exc: Exception) -> str:
    msg = _format_exc(exc).lower()
    noisy = (
        "closedresourceerror",
        "unexpected asgi message",
        "broken pipe",
        "connection closed",
        "client disconnected",
    )
    if any(token in msg for token in noisy) and tool_name in {"seed_agent_task_execute", "seed_agent_run"}:
        return "transport may have closed after dispatch; check task/job status before retrying"
    return ""


def _discover_seed_mcp_server_dir() -> str:
    """Resolve the integrated-repo `mcp-server` directory."""
    env_dir = (os.environ.get("SEED_MCP_SERVER_DIR") or "").strip()
    candidates: list[Path] = []
    if env_dir:
        candidates.append(Path(env_dir).expanduser())

    here = Path(__file__).resolve()
    for parent in here.parents:
        candidates.append(parent / "mcp-server")
        candidates.append(parent / "seed-email-service" / "mcp-server")

    seen: set[str] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        if resolved.is_dir() and (resolved / "server.py").is_file():
            return key

    return str((Path(__file__).resolve().parents[3] / "mcp-server").resolve())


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
        self.server_path = os.path.abspath(server_path or _discover_seed_mcp_server_dir())
        self._tools: Dict[str, callable] = {}
        self._tool_info: Dict[str, ToolInfo] = {}
        self._dynamic_tool_names: set[str] = set()
        self._connected = False
        self._server_module = None
        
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
            server_file = os.path.join(self.server_path, "server.py")
            if not os.path.isfile(server_file):
                raise ImportError(f"server.py not found under {self.server_path}")

            module_name = "_seed_mcp_server_direct"
            seed_server = sys.modules.get(module_name)
            if seed_server is None:
                spec = importlib.util.spec_from_file_location(module_name, server_file)
                if spec is None or spec.loader is None:
                    raise ImportError(f"failed to load module spec from {server_file}")
                seed_server = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = seed_server
                spec.loader.exec_module(seed_server)

            self._server_module = seed_server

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
            self._dynamic_tool_names = set()
            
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
            
            print(
                f"[DirectMCPClient] Connected. Loaded {len(self._tools)} tools "
                f"({len(self._dynamic_tool_names)} dynamic)."
            )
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
                # Keep direct static calls only for the construction/build surface.
                if tool.name in self._tools and tool.name in _DIRECT_STATIC_PREFERRED_TOOLS:
                    continue
                    
                # Create wrapper for dynamic call
                # We need to capture tool_name in closure
                def make_wrapper(t_name):
                    def wrapper(**kwargs):
                        return self._call_dynamic_tool(t_name, kwargs)
                    return wrapper
                
                self._tools[tool.name] = make_wrapper(tool.name)
                self._dynamic_tool_names.add(tool.name)
                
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

            # Normalize different FastMCP return shapes across versions:
            # - object with `.content`
            # - tuple(payload, metadata)
            # - list[TextContent]
            blocks = None
            if hasattr(result, "content"):
                blocks = getattr(result, "content")
            elif isinstance(result, tuple) and result:
                head = result[0]
                if hasattr(head, "content"):
                    blocks = getattr(head, "content")
                elif isinstance(head, list):
                    blocks = head
            elif isinstance(result, list):
                blocks = result

            output = []
            if blocks is not None:
                for item in blocks:
                    item_type = getattr(item, "type", None)
                    if item_type == "text":
                        output.append(getattr(item, "text", ""))
                    elif item_type == "image":
                        output.append("[Image Content]")
                    elif item_type == "resource":
                        resource = getattr(item, "resource", None)
                        uri = getattr(resource, "uri", "")
                        output.append(f"[Resource: {uri}]")
                    elif isinstance(item, dict) and item.get("type") == "text":
                        output.append(str(item.get("text", "")))
                    else:
                        output.append(str(item))
            else:
                output.append(str(result))

            return "\n".join(output)
            
        except Exception as e:
            return f"Error executing dynamic tool {tool_name}: {_format_exc(e)}"

    def get_tools(self) -> List[ToolInfo]:
        """Get list of available tools."""
        return list(self._tool_info.values())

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
            return f"Error calling {tool_name}: {_format_exc(e)}"
    
    def reset(self) -> None:
        """Reset the runtime state for a fresh simulation."""
        if self._connected:
            try:
                import runtime
                runtime.runtime.reset()
            except:
                pass


# Singleton client instance
_client: Optional[object] = None


class StreamableHttpMCPClient:
    """Streamable-HTTP client for connecting to an MCP server over HTTP.

    This client keeps a persistent MCP session in a background asyncio loop,
    allowing synchronous `call_tool(...)` usage from the agent code.
    """

    def __init__(self, *, url: str, token: str):
        self.url = (url or "").strip()
        self.token = (token or "").strip()
        self._connected = False
        self._tool_info: Dict[str, ToolInfo] = {}
        self._lock = threading.RLock()

        self._loop_ready = threading.Event()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._group = None

    def _run_loop(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._loop_ready.set()
        self._loop.run_forever()

    def _run(self, coro, *, timeout_seconds: float = 30.0):
        if self._loop is None:
            raise RuntimeError("HTTP client loop is not running.")
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout_seconds)

    async def _async_connect(self) -> None:
        from mcp.client.session_group import ClientSessionGroup, StreamableHttpParameters

        if not self.url:
            raise ValueError("SEED_MCP_URL is required for StreamableHttpMCPClient.")
        if not self.token:
            raise ValueError("SEED_MCP_TOKEN is required for StreamableHttpMCPClient.")

        self._group = ClientSessionGroup()
        await self._group.__aenter__()

        headers = {"Authorization": f"Bearer {self.token}"}
        params = StreamableHttpParameters(url=self.url, headers=headers)
        await self._group.connect_to_server(params)

        # Build tool info from aggregated tools.
        self._tool_info = {}
        for tool in self._group.tools.values():
            schema = getattr(tool, "inputSchema", None) or {}
            props = schema.get("properties", {}) or {}
            required = schema.get("required", []) or []
            param_order = list(props.keys())
            self._tool_info[tool.name] = ToolInfo(
                name=tool.name,
                description=(tool.description or tool.name),
                parameters=props,
                required_params=list(required),
                param_order=param_order,
            )

        self._connected = True

    def connect(self) -> None:
        """Connect to the Streamable-HTTP MCP server."""
        with self._lock:
            if self._connected:
                return
            self._loop_ready.clear()
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()

        if not self._loop_ready.wait(timeout=2.0):
            raise RuntimeError("Failed to start HTTP client event loop thread.")

        # Perform async connect (outside lock).
        try:
            self._run(self._async_connect(), timeout_seconds=30.0)
        except (Exception, asyncio.CancelledError) as exc:
            self.close()
            raise RuntimeError(_explain_http_mcp_failure(self.url, self.token, exc, phase="connect")) from exc

    async def _async_call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        if not self._group:
            raise RuntimeError("Not connected.")

        res = await self._group.call_tool(tool_name, arguments=arguments)

        # Format result content blocks into a printable string.
        out: List[str] = []
        for item in getattr(res, "content", []) or []:
            t = getattr(item, "type", "")
            if t == "text":
                out.append(getattr(item, "text", ""))
            else:
                out.append(str(item))
        return "\n".join([s for s in out if s is not None])

    def call_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        *,
        retry_on_failure: bool = True,
        timeout_seconds: float = 60.0,
    ) -> str:
        if not self._connected:
            raise RuntimeError("Not connected. Call connect() first.")
        try:
            return self._run(self._async_call_tool(tool_name, arguments), timeout_seconds=timeout_seconds)
        except (Exception, asyncio.CancelledError) as first_exc:
            first_msg = _explain_http_mcp_failure(
                self.url,
                self.token,
                first_exc,
                phase=f"call_tool:{tool_name}",
            )
            hint = _transport_noise_hint(tool_name, first_exc)
            if hint:
                first_msg = f"{first_msg}; {hint}"
            if not retry_on_failure:
                return f"Error calling {tool_name}: {first_msg}"
            # Streamable HTTP sessions can become stale after transport hiccups.
            # Reconnect once and retry transparently to reduce transient failures.
            try:
                self.close()
                self.connect()
                return self._run(self._async_call_tool(tool_name, arguments), timeout_seconds=timeout_seconds)
            except (Exception, asyncio.CancelledError) as retry_exc:
                retry_msg = _explain_http_mcp_failure(
                    self.url,
                    self.token,
                    retry_exc,
                    phase=f"retry_call_tool:{tool_name}",
                )
                return f"Error calling {tool_name}: {first_msg}; retry_after_reconnect_failed: {retry_msg}"

    def get_tools(self) -> List[ToolInfo]:
        if not self._connected:
            raise RuntimeError("Not connected. Call connect() first.")
        return list(self._tool_info.values())

    def get_tool_descriptions(self) -> str:
        """Get formatted tool descriptions for LLM prompt."""
        # Reuse the categorizer from DirectMCPClient for consistency.
        static_tools = []
        dynamic_tools = []
        sorted_tools = sorted(self._tool_info.values(), key=lambda x: x.name)
        for info in sorted_tools:
            if hasattr(info, "param_order") and info.param_order:
                args_sig = ", ".join(info.param_order)
            else:
                args_sig = ", ".join(info.parameters.keys())

            desc_line = f"- {info.name}({args_sig}): {info.description}"
            if any(
                k in info.name
                for k in [
                    "create_",
                    "connect_",
                    "configure_",
                    "enable_",
                    "install_",
                    "render_",
                    "compile_",
                    "build_",
                    "start_simulation",
                ]
            ):
                static_tools.append(desc_line)
            else:
                dynamic_tools.append(desc_line)

        lines = ["## Construction & Setup Tools"]
        lines.extend(static_tools)
        lines.append("\n## Operations & Analysis Tools")
        lines.extend(dynamic_tools)
        return "\n".join(lines)

    def close(self) -> None:
        with self._lock:
            if not self._connected and not any([self._group, self._loop, self._thread]):
                return
            loop = self._loop
            group = self._group
            thread = self._thread

        if loop and group:
            try:
                fut = asyncio.run_coroutine_threadsafe(group.__aexit__(None, None, None), loop)
                fut.result(timeout=10.0)
            except Exception:
                pass
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
        if thread:
            try:
                thread.join(timeout=1.0)
            except Exception:
                pass

        with self._lock:
            self._connected = False
            self._tool_info = {}
            self._group = None
            self._loop = None
            self._thread = None
            self._loop_ready.clear()


def get_client():
    """Get or create the singleton MCP client."""
    global _client
    if _client is None:
        mode = (os.environ.get("SEED_MCP_CLIENT_MODE") or "auto").strip().lower()
        use_http = mode == "http" or (mode == "auto" and bool((os.environ.get("SEED_MCP_URL") or "").strip()))
        if use_http:
            url = os.environ.get("SEED_MCP_URL") or ""
            token = os.environ.get("SEED_MCP_TOKEN") or ""
            _client = StreamableHttpMCPClient(url=url, token=token)
        else:
            server_dir = (os.environ.get("SEED_MCP_SERVER_DIR") or "").strip()
            _client = DirectMCPClient(server_path=server_dir or None)
        _client.connect()
    return _client  # type: ignore[return-value]


def call_tool(tool_name: str, arguments: Dict[str, Any]) -> str:
    """Convenience function to call a tool."""
    return get_client().call_tool(tool_name, arguments)
