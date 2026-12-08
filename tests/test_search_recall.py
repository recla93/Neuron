"""The vector fallback ranks nodes by what they know, not by their name.

A question in plain language ("il python lanciato dal repo importa i pacchetti
sbagliati") was compared with node NAMES (`cwd-shadowing`): on the real `ai`
graph the right node reached the top 5 for 3 questions out of 14. Against name +
topic + facts, 8 out of 14 (2026-11-04).
"""
import threading
import zlib

import pytest

from neuron import search
from neuron import server as S
from neuron.models import Graph, Node


class _WordEmbed:
    """One dimension per word: two texts are close when they share words."""
    def embed(self, texts, **_kw):  # batch_size, as fastembed
        for t in texts:
            v = [0.0] * 384
            for w in t.lower().replace(".", " ").split():
                v[zlib.crc32(w.encode()) % 384] += 1.0
            yield v


@pytest.fixture
def words(monkeypatch):
    monkeypatch.setattr(S, "_embedder", _WordEmbed())
    monkeypatch.setattr(S, "_embed_cache", {})
    monkeypatch.setattr(S, "_embed_dim_checked", True)
    monkeypatch.setattr(search, "_RECALL_VECS", {})
    monkeypatch.setattr(search, "_recall_disk", None)
    monkeypatch.setattr(search, "_recall_warming", False)


def _graph():
    g = Graph()
    for kw in ("alfa", "beta"):
        g.add_node(Node(keyword=kw, turn=1, topic="t", domain="general", sentiment="neutral"))
    g.add_episode("alfa", "pacchetti importati dalla cartella sbagliata", 1)
    g.add_episode("beta", "ricetta della torta di mele", 1)
    return g


def test_a_node_is_found_by_its_facts_not_its_name(words):
    hits = S._search_recall("pacchetti importati cartella sbagliata", 2, _graph())
    assert hits[0][0] == "alfa", hits


def test_a_node_with_many_facts_is_judged_on_its_best_one(words):
    """All facts in one text diluted the one that answers: a node with five
    facts lost to a node with a single half-match. One text per fact, best wins."""
    g = Graph()
    for kw in ("alfa", "beta"):
        g.add_node(Node(keyword=kw, turn=1, topic="t", domain="general", sentiment="neutral"))
    for i, fact in enumerate(("uno due tre quattro cinque sei", "sette otto nove dieci undici",
                              "rosso verde blu giallo viola", "nord sud est ovest centro",
                              "pacchetti cartella sbagliata"), 1):
        g.add_episode("alfa", fact, i)
    g.add_episode("beta", "pacchetti cartella vuota", 1)
    assert S._search_recall("pacchetti cartella sbagliata", 1, g)[0][0] == "alfa"


def test_a_new_fact_changes_what_the_node_answers_to(words):
    g = _graph()
    assert S._search_recall("torta mele forno", 1, g)[0][0] == "beta"
    g.add_episode("alfa", "torta mele forno forno forno", 2)
    assert S._search_recall("torta mele forno", 1, g)[0][0] == "alfa"


def test_a_big_backlog_is_embedded_in_the_background(words, monkeypatch):
    """The whole `ai` graph took 47 s to embed: the first query after an
    install must not wait for it. It answers with what is there."""
    gate = threading.Event()

    class _Slow(_WordEmbed):
        def embed(self, texts, **_kw):  # batch_size, as fastembed
            gate.wait(5)
            yield from super().embed(texts)

    g = _graph()                       # names embedded before the slow model arrives
    monkeypatch.setattr(S, "_embedder", _Slow())
    monkeypatch.setattr(search, "_get_embedding", lambda t: next(_WordEmbed().embed([t])))
    monkeypatch.setattr(search, "_RECALL_INLINE_MAX", 1)
    assert S._search_recall("torta mele", 1, g) == []          # returned, did not block
    gate.set()
    for t in threading.enumerate():
        if t.name == "recall-warm":
            t.join(5)
    assert S._search_recall("torta mele", 1, g)[0][0] == "beta"


def test_vectors_survive_a_restart(words, monkeypatch, tmp_path):
    monkeypatch.setattr(search, "_persistable", lambda emb: True)
    monkeypatch.setattr(search, "_recall_path", lambda: str(tmp_path / "rv.bin"))
    g = _graph()
    S._search_recall("pacchetti importati", 1, g)
    assert (tmp_path / "rv.bin").exists()

    class _Refuse:
        def embed(self, texts, **_kw):  # batch_size, as fastembed
            raise AssertionError(f"re-embedded after a restart: {list(texts)}")

    monkeypatch.setattr(search, "_RECALL_VECS", {})          # a new process
    monkeypatch.setattr(search, "_recall_disk", None)
    monkeypatch.setattr(S, "_embedder", _Refuse())
    monkeypatch.setattr(search, "_get_embedding", lambda t: next(_WordEmbed().embed([t])))
    assert S._search_recall("pacchetti importati cartella", 1, g)[0][0] == "alfa"


# --- ADR-016 D6: the recall is usable early on a cold cache --------------------

def test_facts_are_embedded_before_node_texts(words, monkeypatch):
    """With a cold cache the recall waited for every node text too: 44 s on a
    137-text graph (2026-11-08). Facts come first, so they are usable early."""
    order = []
    real = search._embed_recall
    monkeypatch.setattr(search, "_RECALL_INLINE_MAX", 1000)
    monkeypatch.setattr(search, "_embed_recall",
                        lambda emb, eid, texts: order.extend(texts) or real(emb, eid, texts))
    g = _graph()
    search._ensure_recall_vecs(g)
    facts = {search._fact_text(f) for f in g.facts.values()}
    assert set(order[:len(facts)]) == facts, order


def test_a_stored_fact_has_its_vector_at_once(words, tmp_path, monkeypatch):
    """ADR-015 §3.2: the vector is made at the write, so the next recall finds
    the fact even while a cold cache warms in the background."""
    import asyncio
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    asyncio.run(S.call_tool("store_turn", {"facts": [
        {"kind": "fix", "text": "pacchetti importati dalla cartella sbagliata", "concepts": ["python"]}]}))
    f = next(iter(S._g.get().facts.values()))
    assert (search._emb_id(S._embedder), search._fact_text(f)) in search._RECALL_VECS


def test_a_restated_fact_is_stored_and_never_merged(words, tmp_path, monkeypatch):
    """ADR-015 D6: a close fact is never merged; the model decides with
    `supersedes`. The "#new is similar to #old" note is gone (2026-12-03: 54
    shown, 0 followed)."""
    import asyncio
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    call = lambda facts: asyncio.run(S.call_tool("store_turn", {"facts": facts}))[0].text  # noqa: E731
    call([{"kind": "decision", "text": "no push if something breaks in use", "concepts": ["push"]}])
    out = call([{"kind": "decision", "text": "no push if anything breaks in use", "concepts": ["push"]}])
    assert "is similar to" not in out, out
    assert len([f for f in S._g.get().facts.values() if f["status"] == "active"]) == 2, "never merged"


def test_a_fact_cited_or_confirmed_counts_one_use_a_shared_concept_does_not(words, tmp_path, monkeypatch):
    """ADR-015 D8: named by #id in a later fact, or confirmed (GM's Stop hook
    does it when the reply used the fact) = used. Writing about the same
    CONCEPT after it was shown is not use (until 2026-11-16 it was: 50 of 81
    confirmed live facts had only that)."""
    import asyncio
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    call = lambda tool, args: asyncio.run(S.call_tool(tool, args))[0].text  # noqa: E731
    call("store_turn", {"facts": [
        {"kind": "fix", "text": "pacchetti importati dalla cartella sbagliata", "concepts": ["python"]},
        {"kind": "decision", "text": "the user tests before committing", "concepts": ["python"]}]})
    g = S._g.get()
    fix, habit = (next(f for f in g.facts.values() if f["kind"] == k) for k in ("fix", "decision"))

    shown = call("pre_turn", {"topic": "pacchetti importati cartella sbagliata",
                              "keywords": ["python"], "profile": True})
    assert f"#{fix['id']}" in shown, shown         # the confirm hint is opt-in since 2026-11-14
    call("store_turn", {"facts": [{"kind": "decision", "text": "run python with -I", "concepts": ["python"]}]})
    assert (fix["confirmed"], habit["confirmed"]) == (0, 0), "a shared concept is not use"
    call("store_turn", {"facts": [{"kind": "idea", "text": f"generalize #{fix['id']}", "concepts": ["rust"]}]})
    assert fix["confirmed"] == 1
    out = call("confirm", {"facts": [f"#{fix['id']}"]})
    assert fix["id"] in out and fix["confirmed"] == 2
    # ADR-021 D1: the Stop hook also reports what was shown; both survive a reload,
    # and a new version carries its predecessor's showings with its uses.
    call("confirm", {"facts": [], "shown": [fix["id"], habit["id"], "nosuchid"]})
    assert (fix["shown"], habit["shown"]) == (1, 1)
    call("store_turn", {"facts": [{"kind": "fix", "text": "pacchetti importati: usare -I",
                                   "concepts": ["python"], "supersedes": fix["id"]}]})
    again = GraphRegistry(graphs_dir=str(tmp_path)).get()
    new = next(f for f in again.facts.values() if f["supersedes"] == fix["id"])
    assert (new["confirmed"], new["shown"]) == (3, 2)
    assert again.facts[habit["id"]]["shown"] == 1


# --- the gist (2026-11-12): recall shows the short form, search reads the text ----

def test_a_gist_is_stored_shown_and_expanded(words, tmp_path, monkeypatch):
    import asyncio
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    call = lambda tool, args: asyncio.run(S.call_tool(tool, args))[0].text  # noqa: E731
    long_text = "pacchetti importati dalla cartella sbagliata perche' -m mette la cwd in testa a sys.path"
    call("store_turn", {"facts": [{"kind": "fix", "text": long_text, "concepts": ["python"],
                                   "gist": "fix: -m imports from cwd -> run with -I"}]})
    f = next(iter(S._g.get().facts.values()))
    assert f["gist"] == "fix: -m imports from cwd -> run with -I"

    out = call("pre_turn", {"topic": "pacchetti importati cartella sbagliata"})
    assert "fix: -m imports from cwd -> run with -I +" in out and long_text not in out, out
    assert long_text in call("pre_turn", {"topic": f"#{f['id']}"})        # the full text on request
    assert "No fact with id" in call("pre_turn", {"topic": "#deadbeef"})
    question = call("pre_turn", {"topic": f"cosa dice #{f['id']} sui pacchetti?"})   # a question:
    assert question.startswith("[neuron] ctx=") and long_text not in question, question  # normal recall

    # The gist survives a save and a reload of the store.
    S._g.get().save_sqlite(S._g._db_path(S._g.active), context=S._g.active, force=True)
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    assert S._g.get().facts[f["id"]]["gist"] == "fix: -m imports from cwd -> run with -I"


def test_a_fact_without_gist_is_shown_as_before():
    from neuron.models import fact_shown
    assert fact_shown({"text": "full text", "gist": ""}) == "full text"
    assert fact_shown({"text": "full text"}) == "full text"
    assert fact_shown({"text": "full text", "gist": "short"}) == "short +"
    # a procedure's steps are the point: never cut to its gist
    assert fact_shown({"kind": "procedure", "text": "When X: do A, then B.", "gist": "X: A"}) == "When X: do A, then B."


def test_an_old_store_without_the_gist_column_loads_and_is_upgraded(tmp_path):
    """A store written before the gist reads '' and gets the column at its next save."""
    from neuron import db as _db
    from neuron.models import Graph
    path = str(tmp_path / "graph_default.db")
    g = Graph()
    g.add_fact("fix", "old fact", ["x"], 1)
    g.save_sqlite(path, context="default", force=True)
    con = _db.connect_local(path)   # the store's own driver: stdlib sqlite3 misses its WAL
    con.execute("ALTER TABLE facts DROP COLUMN gist")
    con.commit()
    con.close()
    g2 = Graph()
    g2.load_sqlite(path, context="default")
    assert next(iter(g2.facts.values()))["gist"] == ""
    g2.save_sqlite(path, context="default", force=True)
    con = _db.connect_local(path)
    assert "gist" in {r[1] for r in con.execute("PRAGMA table_info(facts)")}
    con.close()


def test_a_gist_cut_at_the_limit_ends_at_a_whole_word():
    """2026-12-03: 23 live gists sat at GIST_MAX_CHARS, cut mid-word
    ('release runs s +'). Shown, they end at their last whole word."""
    from neuron.models import GIST_MAX_CHARS, fact_shown
    cut = ("word " * 40)[:GIST_MAX_CHARS - 2] + "ab"          # ends inside a word
    assert len(cut) == GIST_MAX_CHARS
    shown = fact_shown({"kind": "fact", "gist": cut, "text": "full"})
    assert shown.endswith(" +") and not shown[:-2].endswith("ab") and shown[:-2].endswith("word")
    short = fact_shown({"kind": "fact", "gist": "a short gist", "text": "full"})
    assert short == "a short gist +"
    assert fact_shown({"kind": "procedure", "gist": cut, "text": "full"}) == "full"


def test_a_reply_that_says_a_fact_again_counts_a_use_apart_from_confirmed(words, tmp_path, monkeypatch):
    """2026-12-07: the reply's lines are matched to the shown facts by meaning
    (`used_reply`), apart from `confirmed`, which also inherits and counts
    citations. A shown fact the reply never touches gets nothing."""
    import asyncio
    from neuron.registry import GraphRegistry
    monkeypatch.setattr(S, "_g", GraphRegistry(graphs_dir=str(tmp_path)))
    monkeypatch.setattr(S, "TURSO_ENGINE", False)
    call = lambda tool, args: asyncio.run(S.call_tool(tool, args))[0].text  # noqa: E731
    call("store_turn", {"facts": [
        {"kind": "fix", "text": "stop both worker processes before pip install", "concepts": ["worker process"]},
        {"kind": "decision", "text": "carbonara needs guanciale and pecorino", "concepts": ["recipe"]}]})
    g = S._g.get()
    fix, other = (next(f for f in g.facts.values() if f["kind"] == k) for k in ("fix", "decision"))
    call("confirm", {"facts": [], "shown": [fix["id"], other["id"]],
                     "reply": "First I will stop both worker processes before pip install.\nThen the tests."})
    assert (fix["used_reply"], other["used_reply"], fix["confirmed"]) == (1, 0, 0)
    call("confirm", {"facts": [other["id"]], "shown": [other["id"]], "reply": ""})
    assert other["used_reply"] == 1, "the hook's word match counts as a reply use too"
    call("confirm", {"facts": [fix["id"]], "confidence": -1, "shown": [], "reply": ""})
    call("confirm", {"facts": [fix["id"]]})
    assert fix["used_reply"] == 1, "a refute or the model's own confirm is not a use seen in the reply"
    call("store_turn", {"facts": [{"kind": "fix", "text": "stop the workers, then pip install --no-deps",
                                   "concepts": ["worker process"], "supersedes": other["id"]}]})
    again = GraphRegistry(graphs_dir=str(tmp_path)).get()
    assert (again.facts[fix["id"]]["used_reply"], again.facts[other["id"]]["used_reply"]) == (1, 1)


def test_a_long_reply_is_read_at_its_head_and_its_tail(monkeypatch):
    """09/12: only the first chunks were embedded; the answer at the end was not."""
    seen = []
    monkeypatch.setattr(S, "_get_embedding", lambda t: (seen.append(t), [1.0, 0.0])[1])
    monkeypatch.setattr(S, "_fact_graph", lambda fid, g: None)
    reply = "\n".join(f"line number {i:03d} of a very long agentic turn" for i in range(300))
    S._used_in_reply(reply, [], None)            # no facts: nothing embedded
    assert seen == []
    g = type("G", (), {"facts": {"f": {"text": "a fact"}}})()
    monkeypatch.setattr(S, "_fact_graph", lambda fid, gr: g)
    S._used_in_reply(reply, ["f"], None)
    assert "line number 000 of a very long agentic turn" in seen and "line number 299 of a very long agentic turn" in seen
    assert len(seen) == S.USE_REPLY_CHUNKS + 1   # the chunks, then the fact
