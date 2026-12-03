"""F4 — dry_run su prune: anteprima read-only, nessuna mutazione né save."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))


def _graph():
    from neuron.models import Graph, Node, Link
    g = Graph(); g.turn_count = 30
    for kw in ("a", "b", "c"):
        g.add_node(Node(keyword=kw, turn=1, topic="t", domain="d", sentiment="neutral"))
    g.add_link(Link("a", "b", "deepening", "tangential", "", 1, 1, inactive_turns=99))
    # a and b keep a link through c: a-b is not anyone's last link, so it expires.
    g.add_link(Link("a", "c", "deepening", "strong", "", 1, 1))
    g.add_link(Link("b", "c", "deepening", "strong", "", 1, 1))
    return g


def test_expired_tangential_is_readonly():
    g = _graph()
    assert len(g.expired_tangential()) == 1
    assert len(g.links) == 3               # untouched
