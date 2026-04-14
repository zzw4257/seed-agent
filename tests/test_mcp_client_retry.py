import asyncio
from types import SimpleNamespace

import mcp_client.client as client_module
from mcp_client.client import DirectMCPClient, StreamableHttpMCPClient


def test_streamable_http_client_retries_once_after_failure():
    client = StreamableHttpMCPClient(url="http://127.0.0.1:8000/mcp", token="t")
    client._connected = True

    state = {"run_calls": 0, "close_calls": 0, "connect_calls": 0}

    def fake_run(coro, *, timeout_seconds: float = 30.0):
        state["run_calls"] += 1
        coro.close()
        if state["run_calls"] == 1:
            raise RuntimeError("transport hiccup")
        return '{"ok":true}'

    def fake_close():
        state["close_calls"] += 1

    def fake_connect():
        state["connect_calls"] += 1
        client._connected = True

    client._run = fake_run  # type: ignore[method-assign]
    client.close = fake_close  # type: ignore[method-assign]
    client.connect = fake_connect  # type: ignore[method-assign]

    out = client.call_tool("workspace_list", {})
    assert out == '{"ok":true}'
    assert state["run_calls"] == 2
    assert state["close_calls"] == 1
    assert state["connect_calls"] == 1


def test_streamable_http_client_returns_readable_error_when_retry_fails():
    client = StreamableHttpMCPClient(url="http://127.0.0.1:8000/mcp", token="t")
    client._connected = True

    def always_fail(coro, *, timeout_seconds: float = 30.0):
        coro.close()
        raise RuntimeError()

    client._run = always_fail  # type: ignore[method-assign]
    client.close = lambda: None  # type: ignore[method-assign]
    client.connect = lambda: None  # type: ignore[method-assign]

    out = client.call_tool("workspace_list", {})
    assert "Error calling workspace_list" in out
    assert "RuntimeError()" in out
    assert "retry_after_reconnect_failed" in out


def test_streamable_http_client_can_disable_retry_for_non_idempotent_calls(monkeypatch):
    client = StreamableHttpMCPClient(url="http://127.0.0.1:8000/mcp", token="t")
    client._connected = True

    state = {"run_calls": 0, "close_calls": 0, "connect_calls": 0}

    def always_fail(coro, *, timeout_seconds: float = 30.0):
        state["run_calls"] += 1
        coro.close()
        raise RuntimeError("transport hiccup")

    def fake_close():
        state["close_calls"] += 1

    def fake_connect():
        state["connect_calls"] += 1

    client._run = always_fail  # type: ignore[method-assign]
    client.close = fake_close  # type: ignore[method-assign]
    client.connect = fake_connect  # type: ignore[method-assign]
    monkeypatch.setattr(client_module, "_probe_http_auth", lambda *args, **kwargs: (None, ""))

    out = client.call_tool("seed_agent_task_execute", {}, retry_on_failure=False)
    assert out.startswith("Error calling seed_agent_task_execute: transport hiccup")
    assert state["run_calls"] == 1
    assert state["close_calls"] == 0
    assert state["connect_calls"] == 0


def test_streamable_http_client_honors_custom_timeout_seconds():
    client = StreamableHttpMCPClient(url="http://127.0.0.1:8000/mcp", token="t")
    client._connected = True

    observed = {"timeout_seconds": None}

    def fake_run(coro, *, timeout_seconds: float = 30.0):
        observed["timeout_seconds"] = timeout_seconds
        coro.close()
        return '{"ok":true}'

    client._run = fake_run  # type: ignore[method-assign]

    out = client.call_tool("seed_agent_task_execute", {}, retry_on_failure=False, timeout_seconds=180.0)
    assert out == '{"ok":true}'
    assert observed["timeout_seconds"] == 180.0


def test_streamable_http_client_explains_cancelled_error_as_auth_failure(monkeypatch):
    client = StreamableHttpMCPClient(url="http://127.0.0.1:8100/mcp", token="wrong-token")
    client._connected = True

    def cancelled(coro, *, timeout_seconds: float = 30.0):
        coro.close()
        raise asyncio.CancelledError()

    monkeypatch.setattr(client_module, "_probe_http_auth", lambda *args, **kwargs: (401, ""))
    client._run = cancelled  # type: ignore[method-assign]
    client.close = lambda: None  # type: ignore[method-assign]
    client.connect = lambda: None  # type: ignore[method-assign]

    out = client.call_tool("seed_agent_task_begin", {}, retry_on_failure=False)
    assert "Error calling seed_agent_task_begin" in out
    assert "probable invalid bearer token" in out
    assert "HTTP 401 Unauthorized" in out


def test_streamable_http_client_marks_transport_noise_for_task_execute(monkeypatch):
    client = StreamableHttpMCPClient(url="http://127.0.0.1:8100/mcp", token="t")
    client._connected = True

    def noisy_failure(coro, *, timeout_seconds: float = 30.0):
        coro.close()
        raise RuntimeError("ClosedResourceError: sender already closed")

    monkeypatch.setattr(client_module, "_probe_http_auth", lambda *args, **kwargs: (400, ""))
    client._run = noisy_failure  # type: ignore[method-assign]
    client.close = lambda: None  # type: ignore[method-assign]
    client.connect = lambda: None  # type: ignore[method-assign]

    out = client.call_tool("seed_agent_task_execute", {}, retry_on_failure=False)
    assert "Error calling seed_agent_task_execute" in out
    assert "check task/job status before retrying" in out


def test_direct_client_parses_tuple_wrapped_dynamic_tool_result():
    class FakeText:
        type = "text"
        text = '{"workspaces":[]}'

    class FakeServer:
        async def call_tool(self, tool_name, arguments):
            return ([FakeText()], {"meta": "ok"})

    client = DirectMCPClient(server_path="/tmp/not-used")
    client._mcp_server = FakeServer()
    out = client._call_dynamic_tool("workspace_list", {})
    assert out == '{"workspaces":[]}'


def test_direct_client_prefers_dynamic_runtime_tools_over_static_ones():
    class FakeText:
        type = "text"

        def __init__(self, text):
            self.text = text

    class FakeTool:
        def __init__(self, name, *, description="desc", schema=None):
            self.name = name
            self.description = description
            self.inputSchema = schema or {"properties": {}, "required": []}

    class FakeServer:
        def __init__(self):
            self.calls = []

        async def list_tools(self):
            return [
                FakeTool("create_as"),
                FakeTool("traceroute"),
                FakeTool("workspace_list"),
            ]

        async def call_tool(self, tool_name, arguments):
            self.calls.append((tool_name, arguments))
            return [FakeText(f'dynamic:{tool_name}')]

    static_calls = []

    def static_create_as(**kwargs):
        static_calls.append(("create_as", kwargs))
        return "static:create_as"

    def static_traceroute(**kwargs):
        static_calls.append(("traceroute", kwargs))
        return "static:traceroute"

    client = DirectMCPClient(server_path="/tmp/not-used")
    client._server_module = SimpleNamespace(mcp=FakeServer())
    client._tools = {
        "create_as": static_create_as,
        "traceroute": static_traceroute,
    }
    client._tool_info = {
        "create_as": client_module.ToolInfo(name="create_as", description=""),
        "traceroute": client_module.ToolInfo(name="traceroute", description=""),
    }
    client._connected = True

    client._discover_dynamic_tools()

    assert client.call_tool("create_as", {"asn": 1}) == "static:create_as"
    assert client.call_tool("traceroute", {"src_container": "c1", "dst_ip": "1.1.1.1"}) == "dynamic:traceroute"
    assert client.call_tool("workspace_list", {}) == "dynamic:workspace_list"
    assert static_calls == [("create_as", {"asn": 1})]
    assert client._mcp_server.calls == [
        ("traceroute", {"src_container": "c1", "dst_ip": "1.1.1.1"}),
        ("workspace_list", {}),
    ]
