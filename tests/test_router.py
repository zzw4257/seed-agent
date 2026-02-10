import agent.nodes.router as router


def test_router_tool_call_bypasses_classifier(monkeypatch):
    def boom(_messages):
        raise AssertionError("LLM classifier should not be called for explicit tool calls")

    monkeypatch.setattr(router, "get_completion", boom)

    res = router.router_node({"user_request": "workspace_list()"})
    assert res["mode"] == "OPS"
    assert res["complexity"] == "SIMPLE"
    assert res["skill_match"] is None

    nxt = router.route_by_complexity({"user_request": "workspace_list()", **res})
    assert nxt == "direct_executor"


def test_router_normalizes_classifier_json(monkeypatch):
    monkeypatch.setattr(
        router,
        "get_completion",
        lambda _messages: '{"mode":"ops","complexity":"simple","skill_match":null,"reasoning":"ok"}',
    )
    res = router.router_node({"user_request": "Attach and refresh"})
    assert res["mode"] == "OPS"
    assert res["complexity"] == "SIMPLE"
    assert res["skill_match"] is None


def test_router_llm_failure_uses_heuristic(monkeypatch):
    def boom(_messages):
        raise RuntimeError("no api key")

    monkeypatch.setattr(router, "get_completion", boom)
    res = router.router_node({"user_request": "接管已运行网络，刷新 inventory 并汇总 BGP 状态"})
    assert res["mode"] == "OPS"
    assert res["complexity"] in {"QUERY", "SCENARIO"}

