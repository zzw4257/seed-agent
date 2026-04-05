import base64
import os
from pathlib import Path

import pytest

from mcp_client.seedops_api import SeedOpsAPI, SeedOpsError


class FakeClient:
    def __init__(self):
        self.calls = []
        self._chunks = [b"hello ", b"world"]

    def call_tool(self, tool_name: str, arguments: dict):
        self.calls.append((tool_name, arguments))
        if tool_name == "workspace_create":
            return '{"workspace_id":"ws1","name":"lab1","created_at":1}'
        if tool_name == "workspace_list":
            return '{"workspaces":[{"workspace_id":"ws1","name":"lab1","attach_type":"compose","updated_at":1}]}'
        if tool_name == "playbook_validate":
            return '{"valid":false,"error":"bad playbook"}'
        if tool_name == "artifact_read_chunk":
            artifact_id = arguments["artifact_id"]
            offset = int(arguments.get("offset") or 0)
            max_bytes = int(arguments.get("max_bytes") or 65536)

            full = b"".join(self._chunks)
            chunk = full[offset : offset + max_bytes]
            eof = (offset + len(chunk)) >= len(full)
            return (
                "{"
                f"\"artifact\":{{\"artifact_id\":\"{artifact_id}\",\"job_id\":\"j1\",\"workspace_id\":\"ws1\",\"name\":\"a\",\"kind\":\"bin\",\"path\":\"/x\",\"size_bytes\":{len(full)},\"created_at\":1}},"
                "\"encoding\":\"base64\","
                f"\"offset\":{offset},\"bytes_read\":{len(chunk)},\"file_size\":{len(full)},\"eof\":{str(eof).lower()},"
                f"\"content_b64\":\"{base64.b64encode(chunk).decode('ascii')}\""
                "}"
            )
        if tool_name == "ops_exec":
            return '{"error":"boom"}'
        return '{"ok":true}'


def test_seedops_api_parses_json_and_raises_on_error(tmp_path: Path):
    api = SeedOpsAPI(client=FakeClient())

    ws = api.workspace_create("lab1")
    assert ws["workspace_id"] == "ws1"

    items = api.workspace_list()
    assert "workspaces" in items

    with pytest.raises(SeedOpsError):
        api.ops_exec("ws1", {"asn": [150]}, "ip route")


def test_seedops_api_raises_on_empty_response():
    class EmptyClient:
        def call_tool(self, tool_name: str, arguments: dict):
            return ""

    api = SeedOpsAPI(client=EmptyClient())
    with pytest.raises(SeedOpsError, match="empty response"):
        api.workspace_list()


def test_seedops_api_surfaces_transport_error_string():
    class ErrClient:
        def call_tool(self, tool_name: str, arguments: dict):
            return "Error calling workspace_list: "

    api = SeedOpsAPI(client=ErrClient())
    with pytest.raises(SeedOpsError, match=r"Error calling workspace_list"):
        api.workspace_list()


def test_seedops_api_download_artifact(tmp_path: Path):
    api = SeedOpsAPI(client=FakeClient())
    out = tmp_path / "out.bin"
    res = api.download_artifact("a1", out_path=str(out), chunk_bytes=5)
    assert res["artifact_id"] == "a1"
    assert out.read_bytes() == b"hello world"


def test_seedops_playbook_validate_returns_invalid_without_raising():
    api = SeedOpsAPI(client=FakeClient())
    res = api.playbook_validate("version: 1\nsteps: []\n")
    assert res["valid"] is False
    assert res["error"] == "bad playbook"
