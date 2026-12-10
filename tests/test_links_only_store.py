"""A store_turn that only links two concepts (2026-12-10).

With no facts and no keywords it was refused for "no usable keywords", which the
model never sent, and the routing note "saved in '<ctx>'" was appended to the
error. A model in the harness retried the same call 35 times."""
import asyncio

import pytest


@pytest.fixture
def S(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from neuron import server as S
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    S._g.switch("graymatter")
    return S


LINK = {"source": "negshadow", "target": "verdict", "link_type": "deepening",
        "weight": "strong", "rationale": "the resume logic keys on the verdict"}


def _call(S, args):
    return asyncio.run(S.call_tool("store_turn", args))[0].text


def test_links_alone_are_stored(S):
    out = _call(S, {"context": "graymatter", "links": [LINK]})
    assert not out.startswith("Validation error"), out
    names = {n.keyword for n in S._g.get().nodes}
    assert {"negshadow", "verdict"} <= names, names


def test_an_error_never_says_saved(S):
    out = _call(S, {"context": "graymatter", "keywords": ["running quickly to the shop"]})
    assert out.startswith("Validation error"), out
    assert "saved in" not in out, out


def test_links_alone_answer_without_the_facts_nudge(S):
    out = _call(S, {"context": "graymatter", "links": [LINK]})
    assert "links: 1 saved" in out and "Pass facts" not in out, out


def test_the_same_links_again_open_no_new_turn(S):
    _call(S, {"context": "graymatter", "links": [LINK]})
    turn = S._g.get().turn_count
    out = _call(S, {"context": "graymatter", "links": [LINK]})
    assert out.startswith("nothing new"), out
    assert S._g.get().turn_count == turn
    assert "saved in" not in out, out
