"""Pendings (2026-11-27): what is left to do lives in one `pending` graph, is
shown at each session start of its project before "where we stopped", and a
fact of the project closes it with supersedes=<its id>."""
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


def _call(S, tool, args):
    return asyncio.run(S.call_tool(tool, args))[0].text


def _start(S):
    return _call(S, "pre_turn", {"topic": "where were we", "profile": True})


def test_pending_lives_apart_shows_first_and_closes(S, tmp_path):
    from neuron.registry import GraphRegistry
    _call(S, "store_turn", {"facts": [
        {"kind": "pending", "text": "Rebuild the GM wheel before pushing.", "concepts": ["wheel"]}]})
    pg = S._g.get("pending")
    (pid, p), = pg.facts.items()
    assert p["kind"] == "pending" and "graymatter" in p["concepts"]
    assert not S._g.get("graymatter").facts                       # not in the project graph
    _call(S, "store_turn", {"facts": [
        {"kind": "habit", "text": "Reply in Italian.", "concepts": ["language"]}]})
    out = _start(S)
    assert f"pending: [next] Rebuild the GM wheel before pushing. #{pid}" in out
    assert out.index("pending: ") < out.index("profile: ")       # first: a hook budget cuts the tail
    assert "contexts: " in out and "pending " not in out.split("contexts: ")[1].split(" — ")[0]

    S._g.switch("mocoder")                                        # another project: not shown
    assert "pending:" not in _start(S)
    S._g.switch("inbox")                                          # the inbox: every project's
    assert f"#{pid}" in _start(S)

    S._g.switch("graymatter")
    rep = _call(S, "store_turn", {"facts": [
        {"kind": "progress", "text": "GM wheel rebuilt into both vendors.", "concepts": ["wheel"],
         "supersedes": pid}]})
    assert f"closes pending #{pid}" in rep
    assert [f["kind"] for f in S._g.get("graymatter").facts.values()] == ["progress"]
    fresh = GraphRegistry(S._g._graphs_dir).get("pending")           # read back from disk
    assert fresh.facts[pid]["status"] == "superseded"
    closer = next(iter(S._g.get("graymatter").facts))
    assert fresh.closed_by(pid) == closer                            # who closed it is kept (09/12)
    assert "pending:" not in _start(S)


def test_pendings_keep_the_plan_order_blockers_first_and_drift_shows(S):
    _call(S, "store_turn", {"facts": [
        {"kind": "pending", "text": "Step one of the plan.", "concepts": ["plan"]},
        {"kind": "pending", "text": "Step two of the plan.", "concepts": ["plan"]},
        {"kind": "pending", "text": "Rebuild the wheel before any push.", "concepts": ["wheel", "blocker"]}]})
    pg = S._g.get("pending")
    old = next(f for f in pg.facts.values() if f["text"].startswith("Step one"))
    old["created_at"] = "2026-01-01T09:00:00"                    # opened long ago, never touched
    texts = [f["text"] for f in S._open_pending("graymatter")]
    assert texts == ["Rebuild the wheel before any push.", "Step one of the plan.", "Step two of the plan."]
    line = _start(S).split("pending: ", 1)[1]
    assert line.startswith("[blocker] Rebuild the wheel")
    assert f"#{old['id']} (01/01, stale " in line


def test_pendings_past_the_cap_are_counted_not_hidden(S, monkeypatch):
    monkeypatch.setattr(S, "PENDING_MAX", 2)
    for i in range(3):
        _call(S, "store_turn", {"facts": [{"kind": "pending", "text": f"Task number {i} left open.",
                                           "concepts": ["task"]}]})
    line = _start(S).split("pending: ", 1)[1]
    shown = line.split(" | +")[0]
    # the oldest by plan order, and the newest (09/12: else a new pending was never seen)
    assert "Task number 0" in shown and "Task number 2" in shown and "Task number 1" not in shown
    assert "+1 more pending" in line


def test_pending_states_order_hide_and_count(S, monkeypatch):
    """2026-12-09, ticket states: the oldest ready is [next] (a queue, 11/12), awaiting_input comes
    after what can be done now, scheduled hides until its day, external is counted."""
    _call(S, "store_turn", {"facts": [
        {"kind": "pending", "text": "Old ready task stays open.", "concepts": ["task"]},
        {"kind": "pending", "text": "Ask the user about the arm code.", "concepts": ["arm"],
         "waits_on": "awaiting_input"},
        {"kind": "pending", "text": "Rerun the classifier around the 20th.", "concepts": ["classifier"],
         "due": "2999-12-20"}]})
    _call(S, "store_turn", {"facts": [
        {"kind": "pending", "text": "Kafka client id for the other project.", "concepts": ["kafka"],
         "waits_on": "external"},
        {"kind": "pending", "text": "Newest ready task to do.", "concepts": ["task"]},
        {"kind": "pending", "text": "Bad state falls back to ready.", "concepts": ["task"],
         "waits_on": "someday", "due": "soon"}]})
    pg = S._g.get("pending")
    sched = next(f for f in pg.facts.values() if f["text"].startswith("Rerun"))
    assert "scheduled" in sched["concepts"] and "due:2999-12-20" in sched["concepts"]
    for f in pg.facts.values():                    # one store per second is not ordered
        f["created_at"] = {"Old": "2026-12-01", "Ask": "2026-12-02", "Bad": "2026-12-03",
                           "Newest": "2026-12-04"}.get(f["text"].split()[0], "2026-12-01") + "T10:00:00"
    line = _start(S).split("pending: ", 1)[1].split(chr(10))[0]
    assert line.startswith("[next] Old ready task"), line
    assert line.index("Bad state") < line.index("Newest ready") < line.index("[awaiting input] Ask"), line
    assert "Rerun" not in line and "Kafka" not in line, line
    assert "+1 scheduled later" in line and "+1 external" in line, line
    shown, *_ = S._plan_pending(S._open_pending("graymatter"), today="2999-12-20")
    assert any(f is sched for f in shown)                                  # due: back in the list
    assert "[due 20/12] Rerun" in S._pending_line(sched)
    # pending (2026-12-11): the user's review lists all of them, the start's order first
    monkeypatch.setattr(S, "_loop_hint_sent", False)
    out = _call(S, "pending", {"project": "graymatter"})
    assert "Neuron loop" not in out, "the model's hint is not the user's output"
    rows = out.splitlines()
    assert rows[0] == "graymatter: 6 open", out
    assert rows[1].startswith("[next] Old ready task") and "[awaiting input] Ask" in rows[4], out
    assert any(r.startswith("[due 20/12] Rerun") for r in rows[5:]), out
    assert any(r.startswith("[external] Kafka") for r in rows[5:]), out
    assert "pending" not in {t.name for t in asyncio.run(S.list_tools())}, "the user's, not the model's"
    assert _call(S, "pending", {"project": "nowhere"}).startswith("context 'nowhere' does not exist")


def test_a_fact_that_works_on_a_pending_takes_it(S, monkeypatch):
    """2026-12-09: models finished pendings and never closed them. A project fact
    close to an open pending puts it in_progress (shown first, as [next]), the
    reply says how to close it, and the handoff lists what is still in progress."""
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_get_embedding", lambda t: [1.0, 0.0] if "wheel" in t.lower() else [0.0, 1.0])
    monkeypatch.setattr(S, "PENDING_TOUCH_SIM", 0.9)
    _call(S, "store_turn", {"facts": [
        {"kind": "pending", "text": "Rebuild the wheel before the push.", "concepts": ["wheel"]},
        {"kind": "pending", "text": "Write the install docs.", "concepts": ["docs"],
         "waits_on": "awaiting_input"}]})
    pg = S._g.get("pending")
    pid = next(i for i, f in pg.facts.items() if f["text"].startswith("Rebuild"))
    out = _call(S, "store_turn", {"facts": [
        {"kind": "progress", "text": "Wheel rebuild half done, tests next.", "concepts": ["wheel"]}]})
    assert f"works on pending #{pid} (now in_progress): if it is done, store a fact with supersedes={pid}" in out, out
    assert "in_progress" in GraphRegistry(S._g._graphs_dir).get("pending").facts[pid]["concepts"]   # on disk
    _call(S, "store_turn", {"facts": [
        {"kind": "pending", "text": "Newer unrelated task.", "concepts": ["misc"]}]})
    assert _start(S).split("pending: ", 1)[1].startswith("[next] Rebuild the wheel")   # taken beats newest
    out = _call(S, "store_turn", {"facts": [
        {"kind": "progress", "text": "Wheel built, vendor tests running.", "concepts": ["wheel"]}]})
    assert f"works on pending #{pid}: if" in out, out                                  # already taken
    out = _call(S, "store_turn", {"handoff": "wheel nearly done."})
    assert f"still in_progress: #{pid} Rebuild the wheel" in out and "docs" not in out.split("still")[1], out
    out = _call(S, "store_turn", {"facts": [
        {"kind": "progress", "text": "Wheel rebuilt, pushed.", "concepts": ["wheel"], "supersedes": pid}]})
    assert f"closes pending #{pid}" in out and "works on" not in out, out


def test_a_fact_that_says_a_pending_is_done_closes_it(S, monkeypatch):
    """2026-12-09: a project fact this close to a pending that says the work is
    finished closes it (on 26 live pairs: 16 closed, all rightly); it is shown at
    the session starts until the next handoff. Partial or negated: only taken."""
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_get_embedding", lambda t: [1.0, 0.0] if "wheel" in t.lower() else [0.0, 1.0])
    monkeypatch.setattr(S, "PENDING_TOUCH_SIM", 0.9)
    monkeypatch.setattr(S, "PENDING_CLOSE_SIM", 0.95)
    _call(S, "store_turn", {"facts": [
        {"kind": "pending", "text": "Rebuild the wheel before the push.", "concepts": ["wheel"]}]})
    pid = next(iter(S._g.get("pending").facts))
    for half in ("Wheel rebuild half done.", "Wheel not fixed yet, build fails.", "Push the wheel once merged."):
        out = _call(S, "store_turn", {"facts": [{"kind": "progress", "text": half, "concepts": ["wheel"]}]})
        assert "closed automatically" not in out and f"works on pending #{pid}" in out, (half, out)
    out = _call(S, "store_turn", {"facts": [
        {"kind": "progress", "text": "Wheel rebuilt and vendor tests passed.", "concepts": ["wheel"]}]})
    closer = next(i for i, f in S._g.get("graymatter").facts.items() if f["text"].startswith("Wheel rebuilt"))
    assert f"closes pending #{pid} (automatically)" in out, out
    fresh = GraphRegistry(S._g._graphs_dir).get("pending")
    assert fresh.facts[pid]["status"] == "superseded" and fresh.closed_by(pid) == closer
    line = _start(S).split("pending: ", 1)[1]
    assert line.startswith(f"closed automatically: Rebuild the wheel before the push. #{pid} (by #{closer}"), line
    _call(S, "store_turn", {"handoff": "wheel done, push next."})
    assert "closed automatically" not in _start(S)                    # seen until the next handoff
