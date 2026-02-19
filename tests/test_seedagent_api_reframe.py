import asyncio
import json
import warnings

from mcp_client.seedagent_api import SeedAgentAPI
from seedagent_mcp.server import mcp


class _FakeToolClient:
    def __init__(self):
        self.calls = []

    def call_tool(self, tool_name: str, arguments: dict):
        self.calls.append((tool_name, dict(arguments)))
        return json.dumps(
            {
                "request_id": "r1",
                "status": "ok",
                "warnings": [],
                "errors": [],
                "api_version": "seed_agent.v2",
                "service_surface": "seed_agent_mcp",
                "agent_core": "seed-agent",
                "canonical_tool": tool_name,
                "deprecated_alias_used": False,
                "deprecations": [],
            }
        )


def _extract_json_from_call_result(out):
    if isinstance(out, tuple) and len(out) >= 2 and isinstance(out[1], dict):
        payload = out[1].get("result")
        if isinstance(payload, str):
            return json.loads(payload)
    raise AssertionError(f"Unexpected tool result shape: {out!r}")


def test_canonical_tools_registered():
    async def _run():
        tools = await mcp.list_tools()
        names = {t.name for t in tools}
        assert "seed_agent_run" in names
        assert "seed_agent_plan" in names
        assert "seed_agent_policy_check" in names
        assert "seed_agent_artifacts_download" in names
        assert "seed_agent_task_catalog" in names
        assert "seed_agent_task_begin" in names
        assert "seed_agent_task_reply" in names
        assert "seed_agent_task_execute" in names
        assert "seed_agent_task_status" in names
        assert "seedagent_ops" in names
        assert "seedagent_compile_playbook" in names
        assert "seedagent_policy_check" in names
        assert "seedagent_artifacts_download" in names

    asyncio.run(_run())


def test_alias_tool_sets_deprecation_metadata():
    async def _run():
        out = await mcp.call_tool(
            "seedagent_policy_check",
            {"command": "birdc show protocols", "policy_profile": "read_only"},
        )
        payload = _extract_json_from_call_result(out)
        assert payload["status"] == "ok"
        assert payload["api_version"] == "seed_agent.v2"
        assert payload["canonical_tool"] == "seed_agent_policy_check"
        assert payload["deprecated_alias_used"] is True
        assert payload["deprecations"]

    asyncio.run(_run())


def test_canonical_tool_has_no_deprecation_marker():
    async def _run():
        out = await mcp.call_tool(
            "seed_agent_policy_check",
            {"command": "birdc show protocols", "policy_profile": "read_only"},
        )
        payload = _extract_json_from_call_result(out)
        assert payload["canonical_tool"] == "seed_agent_policy_check"
        assert payload["deprecated_alias_used"] is False
        assert payload["deprecations"] == []

    asyncio.run(_run())


def test_sdk_canonical_methods_map_to_canonical_tools():
    fake = _FakeToolClient()
    api = SeedAgentAPI(client=fake)

    api.seed_agent_policy_check("birdc show protocols")
    api.seed_agent_plan("summarize bgp")
    api.seed_agent_run("summarize bgp")
    api.seed_agent_artifacts_download("job1")
    api.seed_agent_task_catalog()
    api.seed_agent_task_begin(task_id="T1", objective="demo")
    api.seed_agent_task_reply(session_id="s1", answers_json='{"k":"v"}')
    api.seed_agent_task_execute(session_id="s1")
    api.seed_agent_task_status(session_id="s1")

    called = [name for name, _ in fake.calls]
    assert called == [
        "seed_agent_policy_check",
        "seed_agent_plan",
        "seed_agent_run",
        "seed_agent_artifacts_download",
        "seed_agent_task_catalog",
        "seed_agent_task_begin",
        "seed_agent_task_reply",
        "seed_agent_task_execute",
        "seed_agent_task_status",
    ]


def test_sdk_legacy_methods_emit_deprecation_and_route_to_canonical():
    fake = _FakeToolClient()
    api = SeedAgentAPI(client=fake)

    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter("always")
        api.seedagent_policy_check("birdc show protocols")
        api.seedagent_compile_playbook("summarize bgp")
        api.seedagent_ops("summarize bgp")
        api.seedagent_artifacts_download("job1")

    assert len(records) == 4
    assert all(issubclass(w.category, DeprecationWarning) for w in records)
    called = [name for name, _ in fake.calls]
    assert called == [
        "seed_agent_policy_check",
        "seed_agent_plan",
        "seed_agent_run",
        "seed_agent_artifacts_download",
    ]
