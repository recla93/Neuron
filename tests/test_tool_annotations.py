"""Every tool says what it does to the memory (MCP annotations, 2026-12-08)."""
import pytest


def _hints(t):
    a = t.annotations
    return a if isinstance(a, dict) else a.model_dump(exclude_none=True)


def test_every_tool_is_annotated_and_reads_are_marked_read_only():
    pytest.importorskip("mcp")
    from neuron import server as S
    tools = {t.name: _hints(t) for t in S._all_tools()}
    assert all(h.get("title") and h.get("openWorldHint") is False for h in tools.values())
    assert tools["export"]["readOnlyHint"] and tools["list_contexts"]["readOnlyHint"]
    assert tools["store_turn"]["readOnlyHint"] is False and tools["store_turn"]["destructiveHint"] is False
    assert tools["merge"]["destructiveHint"] and tools["retire"]["destructiveHint"]
