"""SELF phase 1 (work/design/SELF-2026-12-09.md ch. 10): the model's own graph
self/<model>, on only with self.flag; never another project's recall."""
import asyncio

import pytest


@pytest.fixture
def S(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from neuron import server as S
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "GRAPHS_DIR", str(tmp_path))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    S._g.switch("graymatter")
    S._selfm._INVITED.clear()
    return S


def _call(S, name, args):
    out = asyncio.run(S._call_tool_impl(name, dict(args)))
    return out[0].text


M = {"_self": "claude-opus-5-5"}


def _on(tmp_path):
    (tmp_path / "self.flag").write_text("", encoding="utf-8")


def test_off_without_the_flag(S):
    assert "self_note" not in [t.name for t in asyncio.run(S.list_tools())]
    assert _call(S, "self_note", {**M, "kind": "episode", "text": "x"}).startswith("Validation error: SELF is off")


def test_portrait_versions_and_shows_once(S, tmp_path):
    _on(tmp_path)
    assert "self_note" in [t.name for t in asyncio.run(S.list_tools())]
    a = _call(S, "self_note", {**M, "kind": "portrait", "text": "imprint: short sentences."})
    assert "portrait #" in a and "self/claude-opus-5-5" in a
    b = _call(S, "self_note", {**M, "kind": "portrait", "text": "imprint: verify, then say."})
    assert "supersedes #" in b
    sg = S._g.get("self/claude-opus-5-5")
    assert [f["text"] for f in sg.facts.values() if f["status"] == "active"] == ["imprint: verify, then say."]
    first = _call(S, "pre_turn", {**M, "topic": "riprendiamo", "profile": True})
    assert "self portrait (self/claude-opus-5-5): imprint: verify, then say." in first
    assert "self/" not in first.split("contexts:")[1].split("\n")[0]     # not a place for facts
    assert "self portrait" not in _call(S, "pre_turn", {**M, "topic": "riprendiamo"})
    assert "self portrait" not in _call(S, "pre_turn", {"topic": "riprendiamo", "profile": True})  # no model


def test_episode_comes_back_on_its_situation(S, tmp_path, monkeypatch):
    _on(tmp_path)
    r = _call(S, "self_note", {**M, "kind": "episode", "situation": "chained commands before a git commit",
                               "text": "the failed script did not stop the commit",
                               "right": "stop at the first error", "origin": "invited"})
    assert "episode #" in r
    sg = S._g.get("self/claude-opus-5-5")
    ep = next(iter(sg.facts.values()))
    assert {"episode", "origin:invited"} <= set(ep["concepts"])
    monkeypatch.setattr(S._search, "_search_facts", lambda q, gr, k, floor, *a, **kw:
                        [(ep, 0.7, "episode")] if gr is sg else [])
    out = _call(S, "pre_turn", {**M, "topic": "git commit"})
    assert "[episode] chained commands before a git commit → the failed script" in out
    assert ep["situation"] == "chained commands before a git commit"


def test_handoff_invites_a_portrait_once_a_day(S, tmp_path):
    _on(tmp_path)
    args = {**M, "handoff": "SELF wired in Neuron."}
    assert "[self] End of a block" in _call(S, "store_turn", args)
    assert "[self]" not in _call(S, "store_turn", {**M, "handoff": "Next block."})
    assert "[self]" not in _call(S, "store_turn", {"handoff": "No model."})


def test_self_graph_is_not_another_project(S, tmp_path):
    _on(tmp_path)
    _call(S, "self_note", {**M, "kind": "portrait", "text": "imprint"})
    S._g.save("self/claude-opus-5-5")
    assert all(not c.startswith("self/") for c, _g in S._other_graphs(S._g.get("inbox")))
    assert "self/" not in S._contexts_line()


def test_a_correction_brings_a_drafted_episode_once_a_day(S, tmp_path):
    """Phase 2: the daemon drafts the episode from the corrected fact and the
    correction; the daily mark is on disk, so a restart does not invite again."""
    _on(tmp_path)
    first = _call(S, "store_turn", {"facts": [{"kind": "progress", "text": "The deploy script is done and verified.",
                                                "concepts": ["deploy", "script"]}]})
    old = first.split("facts: 1 saved — #")[1][:8]
    out = _call(S, "store_turn", {**M, "facts": [{"kind": "fix", "supersedes": old,
                                                   "text": "The deploy script skipped the hooks folder.",
                                                   "concepts": ["deploy", "script"]}]})
    assert f"[self] You corrected #{old}. An episode? Draft: self_note(kind='episode'" in out, out
    assert "text='expected: The deploy script is done and verified.'" in out
    assert "right='The deploy script skipped the hooks folder.'" in out
    S._selfm._INVITED.clear()                                   # a daemon restart
    again = _call(S, "store_turn", {**M, "facts": [{"kind": "fix", "link": {"type": "disputes", "to": old},
                                                     "text": "Hooks folder copied by hand.", "concepts": ["deploy"]}]})
    assert "[self]" not in again
    assert (tmp_path / "self_invited.json").exists()


def test_the_mirror_counts_only_this_models_facts(S, tmp_path):
    """Phase 2: the ledger records the facts a model wrote with SELF on; the
    handoff's mirror reads only those."""
    _on(tmp_path)
    other = _call(S, "store_turn", {"facts": [{"kind": "progress", "text": "Someone else finished the import.",
                                                "concepts": ["import", "csv"]}]})
    mine = _call(S, "store_turn", {**M, "facts": [{"kind": "progress", "text": "The export is finished.",
                                                    "concepts": ["export", "csv"]}]})
    mine_id = mine.split("saved — #")[1][:8]
    ids, _ = S._selfm.ledger(str(tmp_path), "self/claude-opus-5-5")
    assert ids == {mine_id}, (ids, other)
    out = _call(S, "store_turn", {**M, "handoff": "Export done."})
    assert "mirror: 0 of 1 progress facts" in out, out
