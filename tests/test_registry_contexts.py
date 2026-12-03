"""Contexts must survive a restart, and must be listable before being touched.

Both bugs here were found on a live install on 2026-08-17, and both were silent
— which is why they had lasted: `_active_context.txt` said "ai", no
`graph_ai.db` existed, the running server reported "default", and nothing
anywhere reported the disagreement.
"""

import pathlib
import tempfile

import pytest

from neuron.models import Node
from neuron.registry import GraphRegistry


@pytest.fixture
def graphs_dir():
    return tempfile.mkdtemp(prefix="ctxtest_")


def _node(kw: str) -> Node:
    return Node(keyword=kw, turn=1, topic="t", domain="general",
                sentiment="neutral", salience=5)


def test_active_context_survives_a_restart_before_anything_is_stored(graphs_dir):
    """Switch to a fresh context, restart, and you are still in it.

    An empty context has no file: `save_sqlite` writes nothing when there is
    nothing to write. Restoring the pointer used to be gated on that file
    existing, so switching and restarting before the first turn dropped you back
    into "default" while the pointer kept naming the context you chose — and the
    two never reconciled. The pointer is a name; `get()` materialises the graph
    on demand, here as everywhere else.
    """
    GraphRegistry(graphs_dir=graphs_dir).switch("ai")
    assert not (pathlib.Path(graphs_dir) / "graph_ai.db").exists(), (
        "premessa del test: un contesto vuoto non ha ancora un file")

    restarted = GraphRegistry(graphs_dir=graphs_dir)
    assert restarted.active == "ai", (
        "il contesto scelto e' stato perso al riavvio, e il puntatore su disco "
        "resta a indicarlo: i due non tornano piu' d'accordo")


def test_list_contexts_reports_what_is_on_disk_not_what_this_process_touched(graphs_dir):
    """A context you built yesterday must be listed today, before you touch it.

    `list_contexts` iterated the in-memory dict while calling itself "all
    available contexts": a freshly started server answered with an empty list,
    and a live install reported one context while four had files on disk. What
    is not listed cannot be switched back to, so the contexts were effectively
    unreachable.
    """
    first = GraphRegistry(graphs_dir=graphs_dir)
    for ctx in ("veicoli", "arredamento"):
        first.get(ctx).add_node(_node(f"nodo-{ctx}"))
        first.save(ctx)

    fresh = GraphRegistry(graphs_dir=graphs_dir)          # nothing touched yet
    listed = {c["context"]: c["nodes"] for c in fresh.list_contexts()}
    assert listed == {"veicoli": 1, "arredamento": 1}, (
        f"il disco ha due contesti, l'elenco ne riporta {listed}")


def test_save_all_persists_a_brand_new_context(graphs_dir):
    """The checkpoint must cover the contexts most likely to be lost.

    `save_all` is what BOTH durability nets call: the worker's periodic
    checkpoint and its shutdown handler — the one written precisely so a dirty
    kill on Windows still keeps data. It used to skip seed-loaded contexts
    under the heading "never writes to seed", but it only ever writes to the
    context's own file, and `get()` then warm-started EVERY newly created
    context from the seed. So a fresh context was invisible to both nets and
    survived only if an explicit per-turn `save(ctx)` happened to fire.

    Note what is NOT called here: only `save_all`, never `save(ctx)`.
    """
    reg = GraphRegistry(graphs_dir=graphs_dir)
    reg.switch("ai")
    reg.get("ai").add_node(_node("vault lock"))
    reg.save_all()

    assert (pathlib.Path(graphs_dir) / "graph_ai.db").exists(), (
        "il checkpoint ha saltato il contesto nuovo: al prossimo riavvio sparisce")
    assert [n.keyword for n in GraphRegistry(graphs_dir=graphs_dir).get("ai").nodes] \
        == ["vault lock"]


def test_save_all_still_writes_nothing_for_an_untouched_context(graphs_dir):
    """What the old guard was reaching for, kept — by the right gate.

    A context never modified must not materialise a file. `save_sqlite`
    already returns early when the graph is not dirty, which is
    provenance-independent and therefore correct.
    """
    reg = GraphRegistry(graphs_dir=graphs_dir)
    reg.get("veicoli")                      # no edits
    reg.save_all()
    assert not list(pathlib.Path(graphs_dir).glob("graph_*.db")), (
        "un contesto mai modificato non deve creare un file")


def test_a_context_with_a_stored_turn_comes_back_whole(graphs_dir):
    """The round trip the feature exists for: switch, store, restart, still there."""
    reg = GraphRegistry(graphs_dir=graphs_dir)
    reg.switch("ai")
    reg.get("ai").add_node(_node("vault lock"))
    reg.save("ai")

    restarted = GraphRegistry(graphs_dir=graphs_dir)
    assert restarted.active == "ai"
    assert [n.keyword for n in restarted.get("ai").nodes] == ["vault lock"]


@pytest.mark.parametrize("name", [
    "llm creative generation: translating human creative cognition into weight activation patterns",
    "a:b", "what?", "x" * 41, "../escape",
])
def test_a_new_context_refuses_a_name_that_is_not_a_file_name(graphs_dir, name):
    """2026-11-22 a sentence with a colon became a context: on NTFS the colon
    opened an alternate data stream and 57 facts hid inside a 0-byte file."""
    reg = GraphRegistry(graphs_dir=graphs_dir)
    with pytest.raises(ValueError, match="invalid context name"):
        reg.switch(name)
    assert not list(pathlib.Path(graphs_dir).glob("graph_*"))


@pytest.mark.parametrize("name", ["llm", "studio/bash", "mocoder", "qwen 3.5", "x" * 40])
def test_a_short_label_is_still_a_valid_context(graphs_dir, name):
    assert GraphRegistry(graphs_dir=graphs_dir).switch(name) == name
