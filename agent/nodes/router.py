"""Router node for request classification (build vs ops)."""

from __future__ import annotations

import re
from typing import Any, Dict
from llm import get_completion


ROUTER_SYSTEM_PROMPT = """You are a request classifier for SEED Emulator automation.

First, classify the request MODE:
1. OPS - Operate an already-running network (SeedOps workspaces, inventory, batch ops, playbooks/jobs, artifacts)
2. BUILD - Build a new network topology (create AS/IX/nodes, render/compile/start)

Then classify complexity into ONE of these categories:

1. SIMPLE - Single operation or query (e.g., "create AS 100", "what containers are running")
2. PATTERN - Matches a known pattern (e.g., "create a stub AS", "set up IX peering")
3. SCENARIO - Complex multi-step scenario (e.g., "create 3-AS topology", "BGP hijack lab")
4. QUERY - Information request only, no changes (e.g., "show topology", "export diagram")

Also identify if any skill templates might apply:
- stub_as: Create minimal AS with router and host
- transit_as: Create AS with multiple routers
- ix_peering: Set up IX with BGP peering
- bgp_hijack_lab: Complete BGP hijacking scenario
- email_service_lab: Email server deployment

Output ONLY a JSON object:
{
  "mode": "OPS|BUILD",
  "complexity": "SIMPLE|PATTERN|SCENARIO|QUERY",
  "skill_match": "skill_name or null",
  "reasoning": "brief explanation"
}
"""

_TOOL_CALL_RE = re.compile(r"^\s*([a-zA-Z_]\w*)\s*\(.*\)\s*$", re.DOTALL)

_ALLOWED_MODES = {"OPS", "BUILD"}
_ALLOWED_COMPLEXITY = {"SIMPLE", "PATTERN", "SCENARIO", "QUERY"}

_OPS_TOOL_PREFIXES = (
    "workspace_",
    "events_",
    "inventory_",
    "ops_",
    "routing_",
    "playbook_",
    "job_",
    "jobs_",
    "artifact_",
    "artifacts_",
    "collector_",
    "snapshots_",
    "maintenance_",
)


def _normalize_mode(val: Any) -> str:
    mode = str(val or "BUILD").strip().upper()
    return mode if mode in _ALLOWED_MODES else "BUILD"


def _normalize_complexity(val: Any) -> str:
    c = str(val or "SCENARIO").strip().upper()
    return c if c in _ALLOWED_COMPLEXITY else "SCENARIO"


def _normalize_skill_match(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    if s.lower() in {"null", "none"}:
        return None
    return s


def _heuristic_mode_and_complexity(user_request: str) -> tuple[str, str]:
    req_l = str(user_request or "").lower()

    ops_hints = [
        "seedops",
        "workspace",
        "attach",
        "inventory",
        "selector",
        "logs",
        "exec",
        "bgp",
        "birdc",
        "already running",
        "running network",
        "docker compose",
        "docker-compose",
        "output_dir",
        "output dir",
        "接管",
        "运行中",
        "已运行",
    ]
    build_hints = [
        "create as",
        "topology",
        "build",
        "render",
        "compile",
        "start simulation",
        "seed emulator",
        "seedemu",
        "ix peering",
    ]

    query_hints = [
        "list",
        "show",
        "get",
        "summary",
        "status",
        "what",
        "which",
        "查看",
        "列出",
        "显示",
        "查询",
        "汇总",
        "状态",
    ]

    if any(h in req_l for h in ops_hints):
        mode = "OPS"
    elif any(h in req_l for h in build_hints):
        mode = "BUILD"
    else:
        mode = "BUILD"

    complexity = "QUERY" if any(h in req_l for h in query_hints) else "SCENARIO"
    return mode, complexity


def router_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Classify request and determine execution path.
    
    Returns:
        Updated state with 'complexity' and 'skill_match' fields.
    """
    user_request = str(state.get("user_request", "") or "")

    # If the user already provided a tool call (e.g. `workspace_list()`),
    # bypass the LLM classifier entirely for robustness/offline usage.
    m = _TOOL_CALL_RE.match(user_request.strip())
    if m:
        tool_name = m.group(1)
        mode = "OPS" if any(tool_name.startswith(p) for p in _OPS_TOOL_PREFIXES) else "BUILD"
        return {
            "mode": mode,
            "complexity": "SIMPLE",
            "skill_match": None,
            "router_reasoning": f"Tool call provided ({tool_name}); bypassed classifier.",
        }

    messages = [
        {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
        {"role": "user", "content": user_request}
    ]
    
    try:
        response = get_completion(messages)
    except Exception as e:
        mode, complexity = _heuristic_mode_and_complexity(user_request)
        return {
            "mode": mode,
            "complexity": complexity,
            "skill_match": None,
            "router_reasoning": f"Classifier unavailable; used heuristic fallback. ({e})",
        }
    
    # Parse JSON response
    import json
    try:
        # Extract JSON from response (handle markdown code blocks)
        text = response.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        
        result = json.loads(text)
        mode = _normalize_mode(result.get("mode"))
        complexity = _normalize_complexity(result.get("complexity"))
        skill_match = _normalize_skill_match(result.get("skill_match"))
        reasoning = str(result.get("reasoning", "") or "")
    except (json.JSONDecodeError, IndexError) as e:
        mode, complexity = _heuristic_mode_and_complexity(user_request)
        skill_match = None
        reasoning = f"Failed to parse classifier output; used heuristic fallback. ({e})"

    return {
        "mode": mode,
        "complexity": complexity,
        "skill_match": skill_match,
        "router_reasoning": reasoning,
    }


def route_by_complexity(state: Dict[str, Any]) -> str:
    """Determine next node based on complexity.
    
    Returns:
        "seedops_designer" for OPS mode
        "direct_executor" for SIMPLE/QUERY
        "skill_executor" for PATTERN with skill match
        "designer" for SCENARIO or no skill match
    """
    # Explicit tool calls should always route to direct execution (no LLM),
    # even if they target SeedOps tools.
    req = str(state.get("user_request", "") or "").strip()
    if _TOOL_CALL_RE.match(req):
        return "direct_executor"

    mode = str(state.get("mode", "BUILD")).upper()
    if mode == "OPS":
        return "seedops_designer"

    complexity = str(state.get("complexity", "SCENARIO") or "SCENARIO").strip().upper()
    skill_match = state.get("skill_match")
    
    if complexity in ("SIMPLE", "QUERY"):
        return "direct_executor"
    elif complexity == "PATTERN" and skill_match:
        return "skill_executor"
    else:
        return "designer"
