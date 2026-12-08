"""A project's recall brings ONE fact of another project when it is very close
(2026-11-27): measured on 282 real messages, judged blind, 19 of 21 were useful
at cosine >= 0.60. It adds after the project's own facts, carries its project in
the label, never reaches the flash, and stays out of the inbox (which reads every
graph already)."""
import asyncio

import pytest


@pytest.fixture
def S(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from neuron import server as S
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    monkeypatch.setattr(S, "CROSS_FACT_SIM", 0.60)
    S._g.switch("graymatter")
    return S


def _f(i):
    return {"id": i, "kind": "decision", "concepts": ["risk"], "text": i}


@pytest.fixture
def scores(S, monkeypatch):
    """Per-graph hits; the floor (4th argument) applies as in _search_facts."""
    lists = {}
    monkeypatch.setattr(S._search, "_search_facts", lambda q, gr, k, floor, *a, **kw:
                        [h for h in lists.get(id(gr), []) if h[1] >= floor][:k])
    return lists


def _two_projects(S):
    arb = S._g.get("arbor")
    arb.add_fact("decision", "ARBOR risk is computed over fixed questions.", ["risk"], 1)
    S._g.save("arbor")
    return S._g.get(), arb


def test_the_recall_adds_the_closest_fact_of_another_project_by_its_score(S, scores):
    proj, arb = _two_projects(S)
    scores[id(proj)] = [(_f("own"), 0.70, "risk"), (_f("own2"), 0.62, "risk")]
    scores[id(arb)] = [(_f("a1"), 0.65, "risk")]
    hits = S._fact_hits("q", proj, 3, 0.4, 0.15, cross=True)
    # every own fact stays; the other project's goes where its score puts it,
    # not last, where the hook's trim cut it
    assert [(h[0]["id"], h[2]) for h in hits] == [("own", "risk"), ("a1", "arbor: risk"), ("own2", "risk")]


def test_a_far_fact_of_another_project_stays_out(S, scores):
    proj, arb = _two_projects(S)
    scores[id(arb)] = [(_f("a1"), 0.58, "risk")]           # under 0.60
    assert S._fact_hits("q", proj, 3, 0.4, 0.15, cross=True) == []


def test_the_flash_never_gets_another_projects_fact(S, scores):
    proj, arb = _two_projects(S)
    scores[id(arb)] = [(_f("a1"), 0.90, "risk")]
    assert S._fact_hits("q", proj, 3, 0.4, 0.15) == []    # cross is the recall's alone


def test_zero_turns_it_off(S, scores, monkeypatch):
    proj, arb = _two_projects(S)
    scores[id(arb)] = [(_f("a1"), 0.90, "risk")]
    monkeypatch.setattr(S, "CROSS_FACT_SIM", 0.0)
    assert S._fact_hits("q", proj, 3, 0.4, 0.15, cross=True) == []


def test_the_inbox_does_not_get_it_twice(S, scores):
    _proj, arb = _two_projects(S)
    S._g.switch("inbox")
    scores[id(arb)] = [(_f("a1"), 0.90, "risk")]
    ids = [h[0]["id"] for h in S._fact_hits("q", S._g.get(), 3, 0.4, 0.15, cross=True)]
    assert ids == ["a1"]                                   # once, from the inbox's own reading


def test_a_fact_brought_from_another_project_can_be_confirmed(S):
    _proj, arb = _two_projects(S)
    fid = next(iter(arb.facts))
    out = asyncio.run(S.call_tool("confirm", {"facts": [fid]}))[0].text
    assert fid in out
    from neuron.registry import GraphRegistry
    assert GraphRegistry(S._g._graphs_dir).get("arbor").facts[fid]["confirmed"] == 1


def test_the_ctx_vote_names_the_project_of_the_closest_fact_from_the_inbox(S, scores):
    """Ctx check (2026-12-02): asked for a vote, pre_turn names the project the
    message's closest fact lives in, inbox included; never the special graphs."""
    _proj, arb = _two_projects(S)
    S._g.switch("inbox")
    scores[id(arb)] = [(_f("a1"), 0.61, "risk")]
    vote = S._closest_project_fact("q", S._g.get(), S.CTX_VOTE_SIM)
    assert vote and vote[2] == "arbor" and vote[1] == 0.61
    out = asyncio.run(S.call_tool("pre_turn", {"topic": "come calcoliamo il rischio in arbor", "ctx_vote": True}))[0].text
    assert "ctx-vote: arbor 0.61" in out, out
    plain = asyncio.run(S.call_tool("pre_turn", {"topic": "come calcoliamo il rischio in arbor"}))[0].text
    assert "ctx-vote" not in plain, "only when Gray Matter asks for it"
    two = asyncio.run(S.call_tool("pre_turn", {"topic": "rischio arbor", "ctx_vote": True}))[0].text
    assert "ctx-vote" not in two, "two words say too little to vote"


def test_a_project_session_votes_away_only_when_the_other_project_is_closer(S, scores):
    """Live 2026-12-08: two graymatter messages naming Gray Matter voted qwen on
    qwen's one fact about it (0.861) while graymatter's own was closer (0.871)."""
    proj, arb = _two_projects(S)
    ask = lambda: asyncio.run(S.call_tool(
        "pre_turn", {"topic": "come calcoliamo il rischio in arbor", "ctx_vote": True}))[0].text
    scores[id(arb)] = [(_f("a1"), 0.861, "risk")]
    scores[id(proj)] = [(_f("own"), 0.871, "risk")]
    assert "ctx-vote" not in ask()
    scores[id(proj)] = [(_f("own"), 0.70, "risk")]
    assert "ctx-vote: arbor 0.86" in ask()


def test_move_facts_takes_a_sessions_inbox_facts_to_its_project(S):
    """Ctx check (2026-12-02): Gray Matter moved an inbox session to a project;
    what it already wrote follows it. A copy in the project, the inbox one
    superseded by it (restorable), the moved fact keeps kind, text, concepts."""
    import json
    inbox = S._g.get("inbox")
    a = inbox.add_fact("decision", "The risk layer weighs damage against reward.", ["risk"], 1)["id"]
    b = inbox.add_fact("idea", "Someone else's inbox note.", ["note"], 1)["id"]
    inbox.facts[a]["created_at"] = "2026-11-22T17:10:00"
    S._g.save("inbox")
    S._g.get("arbor")
    out = json.loads(asyncio.run(S.call_tool("move_facts", {"facts": [a, "#ffffffff"], "source": "inbox", "target": "arbor"}))[0].text)
    assert len(out["moved"]) == 1 and out["moved"][0].startswith(a + "->"), out
    new = out["moved"][0].split("->")[1]
    arb = S._g.get("arbor")
    assert arb.facts[new]["text"] == "The risk layer weighs damage against reward."
    assert arb.facts[new]["kind"] == "decision" and arb.facts[new]["concepts"] == ["risk"]
    assert arb.facts[new]["created_at"] == "2026-11-22T17:10:00", "a moved fact keeps its date"
    assert inbox.facts[a]["status"] == "superseded" and inbox.facts[b]["status"] == "active"
    again = json.loads(asyncio.run(S.call_tool("move_facts", {"facts": [a], "source": "inbox", "target": "arbor"}))[0].text)
    assert again["moved"] == [], "a moved fact is not moved twice"
    none = json.loads(asyncio.run(S.call_tool("move_facts", {"facts": [b], "source": "", "target": "arbor"}))[0].text)
    assert none["moved"] == [] and inbox.facts[b]["status"] == "active", "no source, no guess"
    assert "move_facts" not in {t.name for t in asyncio.run(S.list_tools())}, "the daemon's, not the model's"


def test_switch_context_creates_a_context_only_when_asked(S, tmp_path):
    """2026-12-03: switch_context was the one way a model still made a context
    out of nothing ('ai', a sentence with a colon). It now takes the same gate
    as store_turn's context=: an existing one, or new_context=true."""
    S._g.get("mocoder")
    S._g.save("mocoder")
    call = lambda a: asyncio.run(S.call_tool("switch_context", a))[0].text  # noqa: E731

    out = call({"context": "mocoderr"})
    assert out.startswith("context 'mocoderr' does not exist: not switched"), out
    assert "'mocoder'" in out and "new_context=true" in out, out
    assert S._g.active == "graymatter" and not (tmp_path / "graph_mocoderr.db").exists()

    assert call({"context": "mocoder"}) == "Switched to context: mocoder"
    assert call({"context": "spring", "new_context": True}) == "Switched to context: spring"
    assert S._g.active == "spring"


def test_every_store_turn_logs_where_its_facts_went_and_why(S, tmp_path, monkeypatch):
    """2026-12-03: nothing recorded where a fact landed, so the rate of facts
    in the wrong context could not be measured. One JSON line per store_turn."""
    import json
    monkeypatch.setattr(S, "GRAPHS_DIR", str(tmp_path))
    S._g.get("arbor")
    S._g.save("arbor")
    store = lambda a: asyncio.run(S.call_tool("store_turn", a))  # noqa: E731
    store({"facts": [{"kind": "decision", "text": "Risk uses fixed questions.", "concepts": ["risk"]}],
           "context": "arbor"})
    store({"facts": [{"kind": "fix", "text": "The gate reads the newest bench.", "concepts": ["gate"]}],
           "_scope": "graymatter"})
    rows = [json.loads(x) for x in (tmp_path / "placements.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["ctx"], r["via"], r["asked"]) for r in rows] == [
        ("arbor", "context=", "arbor"), ("graymatter", "session", "")]
    assert rows[0]["facts"][0].endswith(" decision") and rows[1]["facts"][0].endswith(" fix")
