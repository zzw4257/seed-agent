"""Summarizer node for generating human-readable output."""

from typing import Dict, Any
from llm import get_completion


SUMMARIZER_SYSTEM_PROMPT = """You are a technical writer summarizing network simulation operations.

Given the execution results, create a clear, professional summary.

Format:
## Summary
Brief overview of what was accomplished.

## Created Resources
- List of ASes, nodes, connections created

## Status
✓ Success / ⚠ Partial / ✗ Failed

## Next Steps (if applicable)
- Any recommended follow-up actions

Keep it concise (under 200 words).
"""


def summarizer_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Generate human-readable summary of execution.
    
    Returns:
        Updated state with 'summary' field.
    """
    tool_calls = state.get("tool_calls", [])
    
    if not tool_calls:
        return {"summary": "No operations were performed."}
    
    # Build execution log
    execution_log = []
    success_count = 0
    fail_count = 0
    
    for tc in tool_calls:
        status = "✓" if tc.success else "✗"
        if tc.success:
            success_count += 1
        else:
            fail_count += 1
        execution_log.append(f"{status} {tc.tool_name}({tc.arguments}) → {tc.result[:100]}...")
    
    # Generate summary with LLM
    messages = [
        {"role": "system", "content": SUMMARIZER_SYSTEM_PROMPT},
        {"role": "user", "content": f"""User Request: {state.get('user_request', 'Unknown')}

Execution Log:
{chr(10).join(execution_log)}

Success: {success_count}, Failed: {fail_count}
"""}
    ]
    
    summary = get_completion(messages)
    
    return {
        "summary": summary,
        "stats": {
            "total": len(tool_calls),
            "success": success_count,
            "failed": fail_count,
        }
    }


def simple_summarizer_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Quick summary without LLM call."""
    tool_calls = state.get("tool_calls", [])
    
    if not tool_calls:
        if state.get("error_message"):
            return {
                "summary": f"## Error\n\n{state['error_message']}",
                "stats": {"total": 0, "success": 0, "failed": 0},
            }
        return {"summary": "No operations performed."}
    
    success_count = sum(1 for tc in tool_calls if tc.success)
    fail_count = len(tool_calls) - success_count
    
    lines = ["## Execution Summary\n"]
    
    for tc in tool_calls:
        status = "✓" if tc.success else "✗"
        lines.append(f"- {status} `{tc.tool_name}`: {tc.result[:80]}")

    if state.get("error_message"):
        lines.append(f"\n**Error**: {state['error_message']}")

    lines.append(f"\n**Total**: {len(tool_calls)} operations ({success_count} success, {fail_count} failed)")
    
    return {
        "summary": "\n".join(lines),
        "stats": {
            "total": len(tool_calls),
            "success": success_count,
            "failed": fail_count,
        }
    }
