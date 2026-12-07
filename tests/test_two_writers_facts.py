"""Two writers on one graph file, each with a graph loaded before the other's save
(a second client, a restart overlapping the old worker): no fact is lost.
The same check as test_refs_table.test_two_writers_no_clobber, for facts."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_two_stale_writers_keep_every_fact(tmp_path):
    from neuron.models import Graph
    p = str(tmp_path / "graph_ai.db")
    g = Graph()
    old = g.add_fact("decision", "Recall floor stays at 0.40.", ["recall", "floor"], turn=1)["id"]
    g.save_sqlite(p, force=True)

    w1 = Graph(); w1.load_sqlite(p)
    w2 = Graph(); w2.load_sqlite(p)          # loaded before w1 saves: stale
    a = w1.add_fact("fix", "Daemon log locked on purge: retry rmtree.", ["daemon", "log"], turn=2)["id"]
    w1.save_sqlite(p)
    b = w2.add_fact("decision", "Recall floor moves to 0.42.", ["recall", "floor"], turn=2, supersedes=old)["id"]
    w2.save_sqlite(p)

    got = Graph(); got.load_sqlite(p)
    assert {old, a, b} <= set(got.facts)
    assert got.facts[b].get("supersedes") == old
    assert got.facts[old]["status"] != "active"      # w1, stale, did not revive it
