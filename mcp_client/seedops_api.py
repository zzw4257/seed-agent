"""SeedOps convenience wrapper for programmatic operations.

SeedOps tools on the server return JSON strings by design. This wrapper:
- Calls tools via the configured MCP client (direct or HTTP)
- Parses JSON into Python dicts
- Provides helpers for common flows (jobs, artifacts download)
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .client import get_client


class SeedOpsError(RuntimeError):
    pass


def _parse_json(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        raise SeedOpsError("SeedOps tool returned empty response.")
    if raw.startswith("Error calling "):
        raise SeedOpsError(raw)
    try:
        data = json.loads(raw)
    except Exception as e:
        raise SeedOpsError(f"Expected JSON from SeedOps tool, got: {raw[:200]!r}") from e
    if not isinstance(data, dict):
        raise SeedOpsError("SeedOps tool returned non-object JSON.")
    return data


@dataclass
class SeedOpsAPI:
    """Thin wrapper around SeedOps MCP tools."""

    client: Any = None

    def __post_init__(self) -> None:
        if self.client is None:
            self.client = get_client()

    def call_json(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        out = self.client.call_tool(tool_name, arguments)
        data = _parse_json(out)
        if "error" in data and data["error"]:
            raise SeedOpsError(f"{tool_name} failed: {data['error']}")
        return data

    # Workspace
    def seedops_capabilities(self) -> Dict[str, Any]:
        return self.call_json("seedops_capabilities", {})

    def workspace_create(self, name: str) -> Dict[str, Any]:
        return self.call_json("workspace_create", {"name": name})

    def workspace_list(self) -> Dict[str, Any]:
        return self.call_json("workspace_list", {})

    def workspace_get(self, workspace_id: str) -> Dict[str, Any]:
        return self.call_json("workspace_get", {"workspace_id": workspace_id})

    def workspace_attach_compose(self, workspace_id: str, output_dir: str) -> Dict[str, Any]:
        return self.call_json("workspace_attach_compose", {"workspace_id": workspace_id, "output_dir": output_dir})

    def workspace_attach_labels(self, workspace_id: str, name_regex: str, label_prefix: str = "org.seedsecuritylabs.seedemu.meta.") -> Dict[str, Any]:
        return self.call_json(
            "workspace_attach_labels",
            {"workspace_id": workspace_id, "name_regex": name_regex, "label_prefix": label_prefix},
        )

    def workspace_refresh(self, workspace_id: str) -> Dict[str, Any]:
        return self.call_json("workspace_refresh", {"workspace_id": workspace_id})

    def workspace_set_visibility(
        self,
        workspace_id: str,
        allowed_selector: Optional[Dict[str, Any]] = None,
        redacted_fields: Optional[list[str]] = None,
    ) -> Dict[str, Any]:
        return self.call_json(
            "workspace_set_visibility",
            {
                "workspace_id": workspace_id,
                "allowed_selector": allowed_selector or {},
                "redacted_fields": list(redacted_fields or []),
            },
        )

    def workspace_get_visibility(self, workspace_id: str) -> Dict[str, Any]:
        return self.call_json("workspace_get_visibility", {"workspace_id": workspace_id})

    # Inventory
    def inventory_list_nodes(self, workspace_id: str, selector: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.call_json("inventory_list_nodes", {"workspace_id": workspace_id, "selector": selector or {}})

    def inventory_get_node(self, workspace_id: str, node_id: str) -> Dict[str, Any]:
        return self.call_json("inventory_get_node", {"workspace_id": workspace_id, "node_id": node_id})

    # Ops
    def ops_exec(self, workspace_id: str, selector: Dict[str, Any], command: str, **kwargs: Any) -> Dict[str, Any]:
        args = {"workspace_id": workspace_id, "selector": selector, "command": command, **kwargs}
        return self.call_json("ops_exec", args)

    def routing_bgp_summary(self, workspace_id: str, selector: Dict[str, Any]) -> Dict[str, Any]:
        return self.call_json("routing_bgp_summary", {"workspace_id": workspace_id, "selector": selector})

    def routing_protocol_summary(
        self,
        workspace_id: str,
        selector: Dict[str, Any],
        backend: str = "auto",
    ) -> Dict[str, Any]:
        return self.call_json(
            "routing_protocol_summary",
            {"workspace_id": workspace_id, "selector": selector, "backend": backend},
        )

    def routing_looking_glass(
        self,
        workspace_id: str,
        selector: Dict[str, Any],
        prefix: str = "",
        backend: str = "auto",
    ) -> Dict[str, Any]:
        return self.call_json(
            "routing_looking_glass",
            {"workspace_id": workspace_id, "selector": selector, "prefix": prefix, "backend": backend},
        )

    # Jobs / playbooks
    def playbook_validate(self, playbook_yaml: str) -> Dict[str, Any]:
        # Unlike most SeedOps tools, playbook_validate can return a structured
        # `{valid: false, error: ...}` response without it being a transport/tool error.
        out = self.client.call_tool("playbook_validate", {"playbook_yaml": playbook_yaml})
        return _parse_json(out)

    def playbook_run(self, workspace_id: str, playbook_yaml: str) -> Dict[str, Any]:
        return self.call_json("playbook_run", {"workspace_id": workspace_id, "playbook_yaml": playbook_yaml})

    def job_get(self, job_id: str) -> Dict[str, Any]:
        return self.call_json("job_get", {"job_id": job_id})

    def job_steps_list(self, job_id: str, since_step_id: int = 0, limit: int = 200) -> Dict[str, Any]:
        return self.call_json("job_steps_list", {"job_id": job_id, "since_step_id": since_step_id, "limit": limit})

    def artifacts_list(self, job_id: str, limit: int = 200) -> Dict[str, Any]:
        return self.call_json("artifacts_list", {"job_id": job_id, "limit": limit})

    def artifact_read_chunk(self, artifact_id: str, *, offset: int = 0, max_bytes: int = 65536) -> Dict[str, Any]:
        return self.call_json("artifact_read_chunk", {"artifact_id": artifact_id, "offset": offset, "max_bytes": max_bytes})

    def download_artifact(
        self,
        artifact_id: str,
        *,
        out_path: str,
        chunk_bytes: int = 65536,
    ) -> Dict[str, Any]:
        """Download an artifact to a local path using artifact_read_chunk."""
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)

        offset = 0
        bytes_written = 0
        with open(p, "wb") as f:
            while True:
                resp = self.artifact_read_chunk(artifact_id, offset=offset, max_bytes=int(chunk_bytes))
                content_b64 = resp.get("content_b64") or ""
                data = base64.b64decode(content_b64.encode("ascii")) if content_b64 else b""
                if data:
                    f.write(data)
                    bytes_written += len(data)
                read_n = int(resp.get("bytes_read") or len(data))
                offset += max(0, read_n)
                if bool(resp.get("eof")):
                    break
                if read_n <= 0:
                    raise SeedOpsError("artifact_read_chunk returned zero bytes without eof=true")

        return {"artifact_id": artifact_id, "out_path": str(p), "bytes_written": bytes_written}
