"""Neuron data models: Node, Link, Graph.

Separated from server.py to break the circular import with registry.py.
"""

from __future__ import annotations

import getpass
import json
import logging
import os
import re
import sqlite3
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from neuron import db as _db

log = logging.getLogger("neuron.models")

__all__ = [
    "Node", "Link", "Graph", "compute_health",
    "register_embed_fn", "pack_vector", "unpack_vector",
    "WEIGHT_ORDER", "VECTOR_DIM", "MAX_NODES", "TANGENTIAL_EXPIRY_TURNS",
    "CONSOLIDATE_SIM_THRESHOLD", "ORPHAN_SALIENCE", "ORPHAN_INACTIVE_TURNS",
    "MAX_REFERENCES",
]

# ---------------------------------------------------------------------------
# Type aliases
# ---------------------------------------------------------------------------

Weight    = str
LinkType  = str
Domain    = str
Sentiment = str
Intent    = str

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
# Tunables read from the environment with the historical value as the default,
# so operators can adjust memory dynamics per deployment without code changes
# (P1 #9). Malformed values silently fall back to the default.
from neuron.config import env_int as _env_int, env_float as _env_float

TANGENTIAL_EXPIRY_TURNS  = _env_int("NEURON_TANGENTIAL_EXPIRY_TURNS", 5)
WEIGHT_ORDER             = {"strong": 3, "medium": 2, "tangential": 1}
SALIENCE_DECAY_THRESHOLD = _env_int("NEURON_SALIENCE_DECAY_THRESHOLD", 5)
SALIENCE_DECAY_AMOUNT    = _env_int("NEURON_SALIENCE_DECAY_AMOUNT", 1)
# Hebbian reinforcement (E2.1): links whose endpoints co-occur in a turn get their
# co_activation_count bumped (at most once per HEBBIAN_COOLDOWN turns, so a single
# chatty turn or rapid repeats can't inflate it), and the weight is promoted at the
# thresholds below. Promotion is monotone (never a downgrade), reusing the atomic
# weight CASE from T11.
HEBBIAN_COOLDOWN         = _env_int("NEURON_HEBBIAN_COOLDOWN", 2)   # min turns between two counts on the same link
HEBBIAN_UPGRADE_MEDIUM   = _env_int("NEURON_HEBBIAN_UPGRADE_MEDIUM", 3)   # co_activation_count promoting tangential -> medium
HEBBIAN_UPGRADE_STRONG   = _env_int("NEURON_HEBBIAN_UPGRADE_STRONG", 8)   # co_activation_count promoting medium    -> strong
# Drift links (E3.1): implicit cross-context associations formed without a rationale
# when a node from another *visited* context surfaces alongside the current keywords.
# Highest noise risk, so the rules are strict: born tangential, one per DRIFT_COOLDOWN
# turns, and pruned faster than intra-context tangentials (DRIFT_EXPIRY_TURNS < 5).
DRIFT_COOLDOWN           = _env_int("NEURON_DRIFT_COOLDOWN", 5)   # min turns between forming/reinforcing the same drift
DRIFT_EXPIRY_TURNS       = _env_int("NEURON_DRIFT_EXPIRY_TURNS", 3)   # inactive turns before a drift link is pruned
# Sleep-mode (E3.3): when a graph is loaded after being idle longer than
# SLEEP_IDLE_SECONDS, it may consolidate.
SLEEP_IDLE_SECONDS       = _env_int("NEURON_SLEEP_IDLE_SECONDS", 1800)     # 30 min idle → sleep-mode on next load

# Facts (ADR-015): the unit of memory. A fact lives in its own table and is
# indexed by its concepts; the node is only an index entry. Facts are
# append-only: an update is a new fact that supersedes the old one, and no
# eviction, merge or orphan drop of a node deletes a fact (until 6.9 all four
# did, with the per-node cap of 5).
FACT_KINDS = ("progress", "decision", "fix", "fact", "idea", "user", "habit", "procedure", "pending",
              "measure", "limit", "surprise")
# Typed edges between facts (2026-11-18). A note found by "#id" in a text could
# not tell a correction from a mention: 24 of 191 real recalls showed progress
# facts as "notes". disputes: src corrects dst. solves / failed_for: src is a
# solution that worked / did not for the procedure dst. comes_from (2026-12-12):
# src is the newer fact, dst the earlier one it comes from (a progress from the
# idea it applied, a decision from the measure that drove it); read from dst it
# is "led_to".
FACT_LINK_TYPES = ("disputes", "solves", "failed_for", "comes_from")
# Advisory length the writer aims at: what governs an injection is pre_turn's
# budget, so a fact past it is kept whole.
EPISODE_MAX_CHARS = _env_int("NEURON_EPISODE_MAX_CHARS", 400)
# Hard cut at the trust boundary only (a runaway or hostile write), not a memory
# limit: 5x the advisory length.
FACT_MAX_CHARS = _env_int("NEURON_FACT_MAX_CHARS", 2000)
# The injected form of a fact (2026-11-12): a short English line the writing
# model gives next to the full text. Recall shows it, search still reads the text.
GIST_MAX_CHARS = _env_int("NEURON_GIST_MAX_CHARS", 120)
# The situation a fact was born in (2026-12-07): the user's question or problem,
# in the words they would use again. Recall matches a message against it on its
# own channel (deja vu); 200 judged messages: 0.54 precision at 0.55, 25 useful
# facts the fact-text recall never showed.
SITUATION_MAX_CHARS = _env_int("NEURON_SITUATION_MAX_CHARS", 200)


def fact_shown(f: dict) -> str:
    """What a fact costs in context: its gist when it has one (a trailing `+`
    says the full text is there: pre_turn(topic="#id")), else its text.
    A procedure always shows its text: its steps and conditions are the point,
    and on 7 failure scenarios (2026-11-18) a gisted procedure led a fresh model
    to the wrong action 3 times in 4 where the full one did not.
    A gist cut at GIST_MAX_CHARS ends at its last whole word (2026-12-03: 23
    live gists ended mid-word, e.g. 'release runs s +')."""
    g = f.get("gist")
    if not g or f.get("kind") == "procedure":
        return f["text"]
    if len(g) >= GIST_MAX_CHARS and " " in g:
        g = g.rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{g} +"


# Fable's need 5 (work/history/PLAN-2026-11-16): a fact with no date reads as true today. A
# recalled fact older than this many days shows its day after its id, unless
# what is shown already opens with a date (about half of the live facts do).
FACT_DATE_DAYS = _env_int("NEURON_FACT_DATE_DAYS", 2)
_SHOWN_DATE = re.compile(r"\b(\d{1,2}/\d{1,2}(/\d{2,4})?|20\d\d-\d\d-\d\d)\b")


def fact_age(f: dict, now: "float | None" = None) -> str:
    """The day the fact was written, as ' (14/11)', when that day is at least
    FACT_DATE_DAYS days back; ' (14/11/2026)' when it is not this year, since
    a bare day reads as this year's. '' otherwise."""
    try:
        t = time.mktime(time.strptime(str(f.get("created_at", ""))[:10], "%Y-%m-%d"))
    except ValueError:
        return ""
    now = now or time.time()
    if (now - t) / 86400 < FACT_DATE_DAYS:
        return ""
    this_year = time.localtime(t).tm_year == time.localtime(now).tm_year
    shown = _SHOWN_DATE.search(fact_shown(f)[:40])
    # a date in the text is enough when it carries the year, or when the fact is this year's
    if shown and (this_year or shown.group(2) or "-" in shown.group(1)):
        return ""
    return time.strftime(" (%d/%m)" if this_year else " (%d/%m/%Y)", time.localtime(t))


# How many of a node's newest facts pre_turn considers. A read window: nothing
# past it is dropped from the store.
EPISODES_PER_NODE = _env_int("NEURON_EPISODES_PER_NODE", 5)
# The embedding model (its vectors must match the store's: vectors of different
# models are not comparable — see load_sqlite). Default since 2026-12-11: Granite
# R2, already the installers' default on every PC since 2026-12-10 (mpnet's useful
# facts with less noise, at MiniLM's memory). mpnet was the default from
# 2026-11-27. A store saved with another model keeps it: the installers read
# saved_embed_model, and a mismatch ignores the vectors, never rewrites them.
DEFAULT_EMBED_MODEL      = "ibm-granite/granite-embedding-97m-multilingual-r2"
EMBED_MODEL              = (os.environ.get("NS_EMBED_MODEL") or DEFAULT_EMBED_MODEL).strip()
# Width of the known models, so choosing one is enough; NS_EMBED_DIM for another
# (a mismatch raises on the first embedding, see search._get_embedding).
_KNOWN_DIMS = {"paraphrase-multilingual-mpnet-base-v2": 768, "paraphrase-multilingual-MiniLM-L12-v2": 384,
               "all-MiniLM-L6-v2": 384, "multilingual-e5-large": 1024,
               "granite-embedding-97m-multilingual-r2": 384}
# Models fastembed does not list, loaded from their own ONNX on the Hub (full name ->
# onnx file, pooling): registered before the first load (search.register_custom).
# Granite R2 (IBM, Apache 2.0, 2026-12-08): mpnet's useful facts with 15% less noise
# on the recall bench, at MiniLM's memory (+0.65 GB), 8192-token input.
CUSTOM_ONNX = {"ibm-granite/granite-embedding-97m-multilingual-r2": ("onnx/model.onnx", "CLS")}
# ("0", or a non-number, means unset: an installer writes 0 for a custom model.)
_dim_env = (os.environ.get("NS_EMBED_DIM") or "").strip()
VECTOR_DIM               = (int(_dim_env) if _dim_env.isdigit() and int(_dim_env) > 0
                            else _KNOWN_DIMS.get(EMBED_MODEL.rsplit("/", 1)[-1], 384))
# Every similarity threshold in Neuron was tuned on mpnet's cosine scale. Another
# model spreads its cosines differently, so a threshold is carried to its scale:
# the value that leaves the same share of text pairs above it (quantile matching,
# scripts/calibrate_embed.py). Knots (mpnet, model); past the last one the line
# runs to (1, 1). A model without knots keeps mpnet's values. 2026-12-08: 675k
# pairs of 1163 real messages and facts; above 0.85 too few pairs for a knot.
_SIM_KNOTS = {
    "paraphrase-multilingual-MiniLM-L12-v2": (
        (0.20, 0.168), (0.25, 0.220), (0.30, 0.271), (0.35, 0.323), (0.40, 0.374), (0.45, 0.426),
        (0.50, 0.477), (0.55, 0.528), (0.60, 0.580), (0.65, 0.630), (0.70, 0.680), (0.75, 0.726),
        (0.80, 0.778), (0.85, 0.840)),
    "granite-embedding-97m-multilingual-r2": (
        (0.20, 0.748), (0.25, 0.760), (0.30, 0.773), (0.35, 0.785), (0.40, 0.798), (0.45, 0.812),
        (0.50, 0.826), (0.55, 0.841), (0.60, 0.858), (0.65, 0.876), (0.70, 0.894), (0.75, 0.911),
        (0.80, 0.929)),
}
# A margin, bonus or penalty is a DIFFERENCE of similarities: it shrinks with the
# scale's slope, not with its position (granite: 0.15 at mpnet is 0.03-0.05).
# The fact floor is tuned on the bench, not carried: for granite 0.82 against 0.798
# carried, slope 0.25 against 0.31 carried (2026-12-08, gsweep.py: mpnet's useful
# facts, 89 vs 91, with 295 shown instead of 348).
# Deja vu for granite: 0.865 against 0.858 carried; 22 messages of 189, precision
# 0.68, 15 useful (mpnet at 0.60: 31, 0.63, 19), work/worker/dejavu.py.
_SIM_PROFILE = {
    "granite-embedding-97m-multilingual-r2": {"slope": 0.25, "fact_floor": 0.82, "dejavu": 0.865},
}


def _profile() -> dict:
    return _SIM_PROFILE.get(EMBED_MODEL.rsplit("/", 1)[-1], {})


def gap(d: float) -> float:
    """An mpnet-scale margin, bonus or penalty, carried to the active model's scale."""
    return round(d * _profile().get("slope", 1.0), 4)


def tuned(key: str, mpnet: float) -> float:
    """A threshold tuned on the bench for the active model, else mpnet's carried."""
    return _profile().get(key, sim(mpnet))


def sim(t: float) -> float:
    """An mpnet-scale similarity threshold, carried to the active model's scale."""
    return _interp(t, False)


def unsim(c: float) -> float:
    """The inverse: a cosine of the active model, read on mpnet's scale. For a
    formula that mixes positions and differences (the deja vu gate), where no
    single carried constant can be right."""
    return _interp(c, True)


def _interp(t: float, back: bool) -> float:
    knots = _SIM_KNOTS.get(EMBED_MODEL.rsplit("/", 1)[-1])
    if not knots:
        return t
    pts = ((0.0, 0.0),) + knots + ((1.0, 1.0),)
    if back:
        pts = tuple((y, x) for x, y in pts)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if t <= x1:
            return round(y0 + (y1 - y0) * (t - x0) / (x1 - x0), 3 if not back else 4)
    return t
# Evict lowest-salience nodes beyond this cap. 500 was reached by the real `ai`
# graph on 2026-11-04: from then on every new concept archived an old one.
# Range and help text live in config.KNOBS (the control center sets it).
from neuron.config import knob_value as _knob_value   # noqa: E402
MAX_NODES                = _knob_value("max_nodes")
# Consolidation (E1.2): merge near-duplicate nodes
# Cosine above which consolidate merges two concepts. Measured 2026-12-02 on the
# live graymatter graph (1216 concepts, every pair >= 0.90 read by hand): a merge
# was right 21/25 at >= 0.95, 24/48 at 0.90-0.95, 2/12 sampled at 0.85-0.90, so
# 0.85 merged ~5 wrong pairs per right one. With distinct_names below: 18 right
# of 19 merged above 0.95 (the wrong one: recenza ~ review, a false friend), at
# the price of 3 right ones skipped (user ~ utente, cost ~ costi: short names;
# co-authored ~ co-authored-by: subset).
CONSOLIDATE_SIM_THRESHOLD = sim(0.95)
_NAME_TOKEN = re.compile(r"[^\W_]+")


def distinct_names(a: str, b: str) -> bool:
    """Two concept names a high cosine must not merge (the 3 error patterns of
    the 02/12 measurement): a name under 5 letters (mpnet on short text is
    noise: java ~ jev 0.928), different numbers (adr-012 ~ adr-023 0.959,
    neuron 7.1 ~ neuron 7, a real write-time merge), or one name's words a
    strict subset of the other's, the narrower concept (memoria ~ memoria-a-fatti)."""
    ta, tb = (set(_NAME_TOKEN.findall(x.lower())) for x in (a, b))
    if min(len("".join(ta)), len("".join(tb))) < 5:
        return True
    if {t for t in ta if t.isdigit()} != {t for t in tb if t.isdigit()}:
        return True
    return ta < tb or tb < ta
ORPHAN_SALIENCE          = 2       # nodes below this salience are droppable
ORPHAN_INACTIVE_TURNS    = 10      # inactive turns before an orphan is pruned
MAX_REFERENCES           = 20      # cap per node on loaded references
# L1 session cache — working memory
SESSION_CACHE_TURNS      = _env_int("NEURON_SESSION_CACHE_TURNS", 10)  # TTL in turns
SESSION_CACHE_MAX        = _env_int("NEURON_SESSION_CACHE_MAX", 8)     # max entries

# ---------------------------------------------------------------------------
# Embedding callback — registered by server.py at startup (lazy, avoids circ.)
# ---------------------------------------------------------------------------

_embed_fn: Callable[[str], list[float]] | None = None


def register_embed_fn(fn: Callable[[str], list[float]]) -> None:
    global _embed_fn
    _embed_fn = fn


def _get_vector(text: str) -> list[float]:
    """Call the registered embedding function, or return zeros if not ready."""
    if _embed_fn is not None:
        return _embed_fn(text)
    return [0.0] * VECTOR_DIM


def compute_health(nodes, links, pruned_count: int, turn_count: int) -> dict:
    """Single source of truth for graph health metrics (P1 #8).

    The status/summary tools each recomputed strong/medium ratios, pruned ratio
    and nodes-per-turn inline; they now all read the same numbers from here.
    Works on any link objects exposing ``.weight`` / ``.link_type``.
    """
    total = len(links)
    strong = sum(1 for lk in links if lk.weight == "strong")
    medium = sum(1 for lk in links if lk.weight == "medium")
    return {
        "total":             total,
        "strong":            strong,
        "medium":            medium,
        "tangential":        total - strong - medium,
        "types":             len({lk.link_type for lk in links}),
        "pruned":            pruned_count,
        "strong_medium_pct": ((strong + medium) / total * 100) if total else 0.0,
        "pruned_pct":        (pruned_count / (total + pruned_count) * 100)
                             if (total + pruned_count) else 0.0,
        "nodes_per_turn":    len(nodes) / max(turn_count, 1),
    }


# ---------------------------------------------------------------------------
# Vector helpers
# ---------------------------------------------------------------------------

def _cos(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two equal-length vectors (0 if a norm is 0)."""
    dot = sum(x * y for x, y in zip(a, b))
    na = (sum(x * x for x in a) ** 0.5) or 1.0
    nb = (sum(y * y for y in b) ** 0.5) or 1.0
    return dot / (na * nb)


def pack_vector(vec: list[float]) -> bytes:
    return struct.pack(f"{len(vec)}f", *vec)


def unpack_vector(data: bytes) -> list[float]:
    return list(struct.unpack(f"{len(data) // 4}f", data))


# ---------------------------------------------------------------------------
# Authorship (ADR-013 4a): who wrote a row, and in which space.
# ---------------------------------------------------------------------------

def owner_identity() -> str:
    """Who is writing: NEURON_USER when set — the name a team already uses for
    refs `by` — else the OS account."""
    name = os.environ.get("NEURON_USER", "").strip()
    if name:
        return name
    try:
        return getpass.getuser()
    except Exception:   # noqa: BLE001 — no USERNAME/LOGNAME and no pwd entry
        return "unknown"


def current_space() -> str:
    """NEURON_SPACE when set. Otherwise a shared remote store belongs to a team
    and a local file to its user (ADR-013 §3.2)."""
    space = os.environ.get("NEURON_SPACE", "").strip()
    if space:
        return space
    return "team:shared" if _db.REMOTE_TURSO else f"personale:{owner_identity()}"


# ---------------------------------------------------------------------------
# Upsert SQL (T12) — targeted writes keyed on natural keys, no global wipe.
# ON CONFLICT DO UPDATE (not INSERT OR REPLACE) preserves the row id, keeping
# load_sqlite's ``ORDER BY id`` stable across updates.
# ---------------------------------------------------------------------------

# `owner` and `space` (ADR-013 4a) are written on INSERT only: no ON CONFLICT
# clause names them, so a row keeps the author who created it however many
# people update it afterwards.
# Rows are keyed by (context, ...) so that multiple contexts can share one
# physical store (Turso Cloud, T11 option B) without colliding — a node "spring"
# in context "java" is distinct from "spring" in "python". Locally each context
# is still a separate file, so the context column is redundant-but-harmless there.
_NODE_UPSERT = (
    "INSERT INTO nodes (context, keyword, turn, topic, domain, sentiment, salience, "
    "entities, tags, refs, trust, owner, space) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(context, keyword) DO UPDATE SET "
    "turn=excluded.turn, topic=excluded.topic, domain=excluded.domain, "
    "sentiment=excluded.sentiment, salience=excluded.salience, "
    "entities=excluded.entities, tags=excluded.tags, refs=excluded.refs, "
    "trust=excluded.trust"
)

_LINK_UPSERT = (
    "INSERT INTO links (context, source, target, link_type, weight, rationale, "
    "created_turn, last_active_turn, inactive_turns, co_activation_count, target_context, "
    "owner, space) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(context, source, target, link_type) DO UPDATE SET "
    "weight=excluded.weight, rationale=excluded.rationale, "
    "created_turn=excluded.created_turn, last_active_turn=excluded.last_active_turn, "
    "inactive_turns=excluded.inactive_turns, "
    "co_activation_count=excluded.co_activation_count, "
    "target_context=excluded.target_context"
)

# Facts are append-only: INSERT OR IGNORE, never an upsert that could rewrite
# another writer's text. Only `status` changes: active -> superseded (a newer
# version), active <-> retired (retire_fact: no replacement, reversible).
_FACT_INSERT = (
    "INSERT OR IGNORE INTO facts (context, id, kind, text, turn, created_at, source, "
    "supersedes, status, confirmed, gist, shown, situation, used_reply, owner, space) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
_CONCEPT_INSERT = ("INSERT OR IGNORE INTO fact_concepts (context, fact_id, keyword) "
                   "VALUES (?,?,?)")

_VEC_UPSERT = ("INSERT OR REPLACE INTO node_vectors (context, keyword, embedding, dim) "
               "VALUES (?,?,?,?)")

# --- Concurrency-safe variants (T11 Fase 2b), used only on the incremental path.
# Salience is applied as a RELATIVE delta (``salience + ?``) instead of writing an
# absolute value, so two members incrementing the same node concurrently both
# count (no lost update); decay is just a negative delta, and ``MAX(0, …)`` keeps
# the clamp — no separate decay semantics needed. The extra trailing ``?`` is the
# per-node delta since this graph's last save.
_NODE_UPSERT_ATOMIC = (
    "INSERT INTO nodes (context, keyword, turn, topic, domain, sentiment, salience, "
    "entities, tags, refs, trust, owner, space) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(context, keyword) DO UPDATE SET "
    "turn=excluded.turn, topic=excluded.topic, domain=excluded.domain, "
    "sentiment=excluded.sentiment, salience=MAX(0, salience + ?), "
    # G2: refs NON viene toccato sul path concorrente — il blob JSON è legacy
    # (read-only), i ref nuovi vivono nella tabella `refs` (append-only).
    "entities=excluded.entities, tags=excluded.tags, "
    # B2/L1: trust segue lo stesso schema delta-relativo della salience —
    # due writer concorrenti sommano entrambi, nessun update perso.
    "trust=MAX(0, trust + ?)"
)

# Weight is promoted monotonically: a concurrent writer can only ever RAISE a
# link's weight (tangential < medium < strong), never silently downgrade it.
_WEIGHT_RANK = ("CASE {c} WHEN 'strong' THEN 3 WHEN 'medium' THEN 2 "
                "WHEN 'tangential' THEN 1 ELSE 0 END")
_LINK_UPSERT_ATOMIC = (
    "INSERT INTO links (context, source, target, link_type, weight, rationale, "
    "created_turn, last_active_turn, inactive_turns, co_activation_count, target_context, "
    "owner, space) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(context, source, target, link_type) DO UPDATE SET "
    "weight=CASE WHEN " + _WEIGHT_RANK.format(c="excluded.weight") + " > "
    + _WEIGHT_RANK.format(c="weight") + " THEN excluded.weight ELSE weight END, "
    "rationale=excluded.rationale, created_turn=excluded.created_turn, "
    "last_active_turn=excluded.last_active_turn, inactive_turns=excluded.inactive_turns, "
    # Hebbian count only ever grows: MAX() so a stale concurrent writer can't lower it.
    "co_activation_count=MAX(co_activation_count, excluded.co_activation_count), "
    "target_context=excluded.target_context"
)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class Node:
    keyword:    str
    turn:       int
    topic:      str
    domain:     Domain
    sentiment:  Sentiment
    salience:   int            = 0
    trust:      float          = 0.0   # B2 — feedback confermato (confirm/confidence)
    entities:   list[str] | None   = None
    tags:       list[str] | None   = None
    references: list[dict] | None  = None
    vector:     list[float] | None = None


@dataclass
class Link:
    source:          str
    target:          str
    link_type:       LinkType
    weight:          Weight
    rationale:       str
    created_turn:    int
    last_active_turn: int
    inactive_turns:  int = 0
    co_activation_count: int = 0   # Hebbian reinforcement counter (E2.1)
    target_context:  str | None = None   # set on drift links → context the target lives in (E3.1)


@dataclass
class Graph:
    nodes:              list[Node]  = field(default_factory=list)
    links:              list[Link]  = field(default_factory=list)
    turn_count:         int         = 0
    session_id:         str         = ""
    last_sentiment:     Sentiment   = "neutral"
    last_topic:         str         = ""
    last_keywords:      list[str]   = field(default_factory=list)
    compressed_summary: str         = ""
    pruned_count:       int         = 0

    # internal bookkeeping — not serialised
    _node_map: dict[str, Node] = field(default_factory=dict)
    _dirty:    bool            = field(default=False)

    # --- Incremental-save change tracking (T12) -----------------------------
    # These record *what* changed since the last save so save_sqlite() can
    # upsert/delete only the delta instead of rewriting the whole graph every
    # turn (cost O(delta) vs O(graph), and — crucially for a shared Turso Cloud
    # store, T11 option B — never a global ``DELETE FROM`` wipe that would drop
    # rows written concurrently by other writers).
    #   nodes  -> keyed by normalized keyword
    #   links  -> keyed by the (source, target, link_type) tuple
    _dirty_nodes:   set = field(default_factory=set)   # keywords to upsert
    _dirty_vectors: set = field(default_factory=set)   # keywords whose vector changed
    _dirty_links:   set = field(default_factory=set)   # link keys to upsert
    _removed_nodes: set = field(default_factory=set)   # keywords to delete
    _removed_links: set = field(default_factory=set)   # link keys to delete
    # Facts (ADR-015): id -> {id, kind, text, turn, created_at, source,
    # supersedes, status, concepts}. Persisted in `facts` + `fact_concepts`.
    facts: dict = field(default_factory=dict)
    # Derived index, rebuilt from the ACTIVE facts: keyword -> [{"turn", "text",
    # "id"}], oldest first. Every reader (pre_turn, recall search, export, promote)
    # reads this, so it keeps the shape the `episodes` table had. It may hold a
    # keyword that is not a node any more: an evicted concept that comes back
    # finds its facts again.
    episodes: dict = field(default_factory=dict)
    _new_facts:     set  = field(default_factory=set)    # fact ids to INSERT
    _new_concepts:  set  = field(default_factory=set)    # (fact_id, keyword) to INSERT
    _moved_concepts: set = field(default_factory=set)    # (fact_id, old keyword) to DELETE
    _fact_status:   set  = field(default_factory=set)    # fact ids whose status changed
    _fact_conf:     set  = field(default_factory=set)    # fact ids whose confirmed/shown/gist changed
    fact_links:     set  = field(default_factory=set)    # (src, dst, type), append-only
    _new_fact_links: set = field(default_factory=set)    # rows to INSERT
    # Archived nodes (merged near-duplicates / dropped orphans) — recoverable,
    # flushed to the _graveyard table on save, then cleared. (E1.2/E1.3)
    _graveyard: list = field(default_factory=list)
    # L1: Session cache — "working memory" of important keywords from this session.
    # Persisted in meta table, survives restarts. Entries expire after
    # SESSION_CACHE_TURNS turns without being mentioned/confirmed.
    _session_cache: dict = field(default_factory=dict)   # {keyword: {"turn": int, "score": float}}
    # Confirm anti-bounce (2026-08-25): keyword -> last turn_count a confirm
    # reinforced it. RUNTIME ONLY (not serialised): with the "useful? confirm(...)"
    # line in pre_turn, confirming costs zero effort and without a cooldown the
    # same node would be inflated every single turn. Same pattern as
    # HEBBIAN_COOLDOWN; NEURON_CONFIRM_COOLDOWN=0 disables it.
    _confirm_at: dict = field(default_factory=dict)
    # Keywords the last get_context/pre_turn actually surfaced. Read once by the
    # next store_turn: a surfaced node that comes back as a keyword was USED,
    # which is the feedback `confirm` asks for and the model never sends.
    # In-memory only, like `_confirm_at`: a restart costs one missed signal.
    _served_last: set = field(default_factory=set)
    # Save mode for the next write:
    #   _needs_full_write  — upsert EVERY in-memory row (not just the dirty delta),
    #     additively (no deletes). Needed when the store may be missing rows we
    #     hold: a fresh graph, or a context warm-started from the seed DB. Safe on
    #     a shared store because it never deletes.
    #   _needs_diff_delete — reconcile: absolute upsert-all + delete store rows no
    #     longer in memory. ONLY for structural ops (merge). This is the single
    #     place a save may delete another writer's rows, so it is never the default.
    # Neither set → incremental atomic delta (the per-turn hot path).
    _needs_full_write:  bool = True
    _needs_diff_delete: bool = False
    # Schema DDL (CREATE/ALTER/index migrations) only needs to run once per
    # process per store — gate it so per-turn saves don't re-probe the schema
    # (important on remote Turso where every statement is an HTTP round-trip).
    # Path whose schema this graph has already created, "" if none. It used to be
    # a bool, which could not tell WHICH file was ready: a graph warm-started
    # from the seed carried _schema_ready=True into a brand-new context, its
    # first save skipped schema creation, and `SELECT ... FROM meta` blew up with
    # "no such table: meta" on a 0-byte file. load_sqlite already guards the same
    # hazard on the read path (T64); the write path did not.
    _schema_ready:  str = field(default="")
    # Per-node salience snapshot at the last load/save. The incremental save
    # persists ``salience - baseline`` as an atomic relative delta (T11 Fase 2b)
    # so concurrent writers on the same node don't lose each other's increments.
    _salience_baseline: dict = field(default_factory=dict)
    _trust_baseline:    dict = field(default_factory=dict)   # B2, stesso pattern
    # Hebbian cooldown: link key -> turn of its last co-activation count. In-memory
    # only (not persisted): losing it on restart merely allows one extra count after
    # a reload, which is harmless anti-noise state, not worth a schema column. (E2.1)
    _coact_cooldown: dict = field(default_factory=dict)
    # Drift cooldown: (source, target, target_context) -> last turn formed/reinforced.
    # In-memory anti-noise, same rationale as _coact_cooldown. (E3.1)
    _drift_cooldown: dict = field(default_factory=dict)
    # Sleep-mode (E3.3): _loaded_ts is the last-active timestamp read at load (transient).
    _loaded_ts: "float | None" = None

    # ------------------------------------------------------------------
    # Node map helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _norm(kw: str) -> str:
        """Normalize keyword: strip + lowercase. Used as map key."""
        return kw.strip().lower()

    def _rebuild_node_map(self) -> None:
        self._node_map.clear()
        for nd in self.nodes:
            self._node_map[self._norm(nd.keyword)] = nd

    def get_node(self, keyword: str) -> Node | None:
        return self._node_map.get(self._norm(keyword))

    # ------------------------------------------------------------------
    # Change tracking (T12)
    # ------------------------------------------------------------------

    @staticmethod
    def _link_key(lk: "Link") -> tuple:
        """Natural key of a link, matching the DB unique index."""
        return (lk.source, lk.target, lk.link_type)

    def mark_node_dirty(self, keyword: str) -> None:
        """Record that a node changed in place so the next save upserts it.

        Call this after mutating a node's fields directly (e.g. ``salience +=``)
        outside of ``add_node`` — otherwise the change is invisible to the
        incremental save and would be lost until a full reconcile.
        """
        kw = self._norm(keyword)
        self._dirty_nodes.add(kw)
        self._removed_nodes.discard(kw)
        self._dirty = True

    def mark_link_dirty(self, link: "Link") -> None:
        """Record that a link changed in place so the next save upserts it."""
        key = self._link_key(link)
        self._dirty_links.add(key)
        self._removed_links.discard(key)
        self._dirty = True

    def mark_vector_dirty(self, keyword: str) -> None:
        """Record that a node's vector must be (re)written on the next save — e.g.
        when it was computed lazily during search because it was missing on disk,
        so the same vector is never recomputed again (E1.1)."""
        kw = self._norm(keyword)
        self._dirty_vectors.add(kw)
        self._dirty = True

    def mark_full_rewrite(self) -> None:
        """Force the next save to reconcile the whole graph (upsert-all +
        delete-stale-by-diff). Use after structural mutations that rewrite
        node/link identity in bulk (e.g. merge), where tracking individual
        keys is unreliable."""
        self._needs_full_write = True
        self._needs_diff_delete = True
        self._dirty = True

    def _record_removed_node(self, keyword: str) -> None:
        kw = self._norm(keyword)
        self._removed_nodes.add(kw)
        self._dirty_nodes.discard(kw)
        self._dirty_vectors.discard(kw)
        self._dirty = True

    def _record_removed_link(self, link: "Link") -> None:
        key = self._link_key(link)
        self._removed_links.add(key)
        self._dirty_links.discard(key)
        self._dirty = True

    # ------------------------------------------------------------------
    # L1: Session cache — working memory
    # ------------------------------------------------------------------

    def cache_add(self, keyword: str, score: float = 1.0) -> None:
        """Add or refresh a keyword in the session cache."""
        kw = self._norm(keyword)
        self._session_cache[kw] = {"turn": self.turn_count, "score": max(0.0, min(1.0, score))}
        # Evict oldest if over cap
        if len(self._session_cache) > SESSION_CACHE_MAX:
            oldest = min(self._session_cache, key=lambda k: self._session_cache[k]["turn"])
            del self._session_cache[oldest]
        self._dirty = True

    def cache_remove(self, keyword: str) -> None:
        """Remove a keyword from the session cache."""
        kw = self._norm(keyword)
        self._session_cache.pop(kw, None)
        self._dirty = True

    def cache_expire(self) -> list[str]:
        """Remove entries older than SESSION_CACHE_TURNS. Returns expired keywords."""
        expired = []
        for kw, entry in list(self._session_cache.items()):
            if (self.turn_count - entry["turn"]) > SESSION_CACHE_TURNS:
                expired.append(kw)
                del self._session_cache[kw]
        if expired:
            self._dirty = True
        return expired

    def cache_get_all(self) -> list[tuple[str, float, int]]:
        """Return all cache entries as (keyword, score, turns_since_add)."""
        return [
            (kw, entry["score"], self.turn_count - entry["turn"])
            for kw, entry in self._session_cache.items()
        ]

    def _reset_tracking(self) -> None:
        """Clear all pending state → the next save is a plain incremental delta."""
        self._dirty = False
        self._needs_full_write = False
        self._needs_diff_delete = False
        self._dirty_nodes.clear()
        self._dirty_vectors.clear()
        self._dirty_links.clear()
        self._removed_nodes.clear()
        self._removed_links.clear()
        self._new_facts.clear()
        self._new_concepts.clear()
        self._moved_concepts.clear()
        self._fact_status.clear()
        self._fact_conf.clear()
        self._new_fact_links.clear()

    def _snapshot_salience(self) -> None:
        """Record current salience/trust per node as the baseline for the next
        incremental save's relative delta (T11 Fase 2b, B2)."""
        self._salience_baseline = {nd.keyword: nd.salience for nd in self.nodes}
        self._trust_baseline = {nd.keyword: nd.trust for nd in self.nodes}

    # ------------------------------------------------------------------
    # Facts (ADR-015) — the unit of memory, indexed by concepts
    # ------------------------------------------------------------------

    def add_fact(self, kind: str, text: str, concepts, turn: "int | None" = None,
                 supersedes: "str | None" = None, source: str = "model", gist: str = "",
                 situation: str = "") -> dict:
        """Store one fact, indexed under ``concepts``. Append-only.

        Returns a REPORT, ``{}`` when nothing was stored (empty text):
        ``stored``, ``id``; ``duplicate`` when the same text is already an active
        fact (its concepts are merged instead of storing a twin, so a retried
        store_turn is idempotent); ``truncated`` (chars cut past FACT_MAX_CHARS);
        ``superseded`` (the id it replaced) or ``supersedes_unknown``.
        An unknown ``kind`` is stored as ``fact``; the caller says so."""
        text = (text or "").strip()
        if not text:
            return {}
        report: dict = {"stored": True}
        if len(text) > FACT_MAX_CHARS:
            report["truncated"] = len(text) - FACT_MAX_CHARS
            text = text[:FACT_MAX_CHARS].rsplit(" ", 1)[0]
        concepts = list(dict.fromkeys(self._norm(c) for c in (concepts or []) if str(c).strip()))
        turn = self.turn_count if turn is None else turn
        twin = next((f for f in self.facts.values()
                     if f["status"] == "active" and f["text"] == text), None)
        if twin:
            report.update(id=twin["id"], duplicate=True)
            # Restating a fact with a gist fills a missing one in place: its id,
            # turn and place in the profile stay (superseding would move them).
            g = " ".join(str(gist or "").split())[:GIST_MAX_CHARS]
            if g and not twin.get("gist"):
                twin["gist"] = g
                self._fact_conf.add(twin["id"])
                self._dirty = True
                report["gist_added"] = True
            s = " ".join(str(situation or "").split())[:SITUATION_MAX_CHARS]   # same rule as the gist
            if s and not twin.get("situation"):
                twin["situation"] = s
                self._fact_conf.add(twin["id"])
                self._dirty = True
                report["situation_added"] = True
            for kw in concepts:
                if kw not in twin["concepts"]:
                    twin["concepts"].append(kw)
                    self._new_concepts.add((twin["id"], kw))
                    self._index_one(kw, twin)
        else:
            import secrets
            fid = secrets.token_hex(4)
            while fid in self.facts:
                fid = secrets.token_hex(4)
            fact = {"id": fid, "kind": kind if kind in FACT_KINDS else "fact",
                    "text": text, "turn": turn,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "source": source, "supersedes": None, "status": "active",
                    "concepts": concepts, "confirmed": 0, "shown": 0,
                    "gist": " ".join(str(gist or "").split())[:GIST_MAX_CHARS],
                    "situation": " ".join(str(situation or "").split())[:SITUATION_MAX_CHARS], "used_reply": 0}
            self.facts[fid] = fact
            self._new_facts.add(fid)
            self._new_concepts.update((fid, kw) for kw in concepts)
            for kw in concepts:
                self._index_one(kw, fact)
            report["id"] = fid
        if supersedes:
            if self.retire(str(supersedes).lstrip("#"), report["id"], mark=not twin):
                report["superseded"] = str(supersedes).lstrip("#")
            else:
                report["supersedes_unknown"] = str(supersedes)
        self._dirty = True
        return report

    def retire(self, old_id: str, by_id: str, mark: bool = True, by: "Graph | None" = None) -> bool:
        """Mark the active fact ``old_id`` superseded by ``by_id``. False when
        there is no such active fact (or it is ``by_id`` itself). ``by``: the
        graph holding ``by_id`` when it is another one (a pending closed by a
        fact of its project); ``mark`` then does nothing."""
        by = by or self
        old = self.facts.get(old_id)
        if not old or old["status"] != "active" or old_id == by_id or by_id not in by.facts:
            return False
        old["status"] = "superseded"
        self._fact_status.add(old_id)
        # D8: superseded means used — the new version carries the
        # old one's confirmations, plus this one.
        by.confirm_fact(by_id, old.get("confirmed", 0) + 1)
        # ...and its showings, plus the one this use came from: used/shown stays a rate.
        by.note_shown(by_id, old.get("shown", 0) + 1)
        # ...and its situation, when the new version brings none: else the deja vu loses it.
        if old.get("situation") and not by.facts[by_id].get("situation"):
            by.facts[by_id]["situation"] = old["situation"]
        for kw in old["concepts"]:
            self.episodes[kw] = [e for e in self.episodes.get(kw, []) if e["id"] != old_id]
        if mark and by is self and not self.facts[by_id].get("supersedes"):
            self.facts[by_id]["supersedes"] = old_id
        self._dirty = True
        return True

    def retire_fact(self, fid: str, restore: bool = False) -> bool:
        """Retire the active fact ``fid`` with no replacement (junk, a test
        residue, a state no longer true), or ``restore`` a retired one. Never a
        delete: the row stays, only its status moves, so it can come back.
        False when the fact is not in the state the call expects."""
        f = self.facts.get(fid)
        frm, to = ("retired", "active") if restore else ("active", "retired")
        if not f or f["status"] != frm:
            return False
        f["status"] = to
        self._fact_status.add(fid)
        for kw in f["concepts"]:
            if restore:
                self._index_one(kw, f)
            else:
                self.episodes[kw] = [e for e in self.episodes.get(kw, []) if e["id"] != fid]
        self._dirty = True
        return True

    def retire_concept(self, keyword: str, turn: int) -> str:
        """Retire a concept: to the graveyard (recoverable with
        reactivate_from_graveyard), its links dropped. Only a concept with no
        active fact: a node must not take memory away unseen, so its facts are
        retired first. Returns "retired", "unknown" or "has active facts"."""
        nd = self.get_node(keyword)
        if nd is None:
            return "unknown"
        k = self._norm(nd.keyword)
        if any(f["status"] == "active" and k in {self._norm(c) for c in f["concepts"]}
               for f in self.facts.values()):
            return "has active facts"
        self._graveyard.append({"keyword": nd.keyword, "salience": nd.salience, "domain": nd.domain,
                                "reason": f"retired by the user (topic: {nd.topic})"[:300], "turn": turn})
        for lk in [lk for lk in self.links if k in (self._norm(lk.source), self._norm(lk.target))]:
            self.remove_link(lk)
        self.nodes.remove(nd)
        self._removed_nodes.add(nd.keyword)      # as stored: the targeted DELETE is exact
        self._session_cache.pop(k, None)
        self._dirty = True
        self._rebuild_node_map()
        return "retired"

    def _index_one(self, kw: str, fact: dict) -> None:
        eps = self.episodes.setdefault(kw, [])
        eps.append({"turn": fact["turn"], "text": fact["text"], "id": fact["id"]})
        eps.sort(key=lambda e: e["turn"])

    def _rebuild_fact_index(self) -> None:
        self.episodes.clear()
        for f in sorted(self.facts.values(), key=lambda f: f["turn"]):
            if f["status"] == "active":
                for kw in f["concepts"]:
                    self.episodes.setdefault(kw, []).append(
                        {"turn": f["turn"], "text": f["text"], "id": f["id"]})

    def _move_concept(self, old: str, new: str) -> None:
        """A merge: every fact indexed under ``old`` is indexed under ``new``."""
        for f in self.facts.values():
            if old in f["concepts"]:
                f["concepts"] = [c for c in f["concepts"] if c != old]
                self._moved_concepts.add((f["id"], old))
                self._new_concepts.discard((f["id"], old))
                if new not in f["concepts"]:
                    f["concepts"].append(new)
                    self._new_concepts.add((f["id"], new))
        self._rebuild_fact_index()
        self._dirty = True

    def import_episodes(self, rows) -> int:
        """Migrate legacy ``(keyword, turn, text)`` episode rows into facts.

        One fact per distinct text, indexed under every keyword that carried it
        (store_turn copied one sentence onto each keyword of the turn), at its
        first turn, kind ``fact`` (the real kind cannot be guessed), source
        ``migration``. A text that is already a fact, in any status, is skipped:
        loading twice, or an old client writing episodes after the migration,
        never makes a twin. Returns how many facts were created."""
        known = {f["text"] for f in self.facts.values()}
        grouped: dict = {}
        for kw, turn, text in rows:
            text = (text or "").strip()
            if not text or text in known:
                continue
            g = grouped.setdefault(text, {"turn": turn or 0, "concepts": []})
            g["turn"] = min(g["turn"], turn or 0)
            g["concepts"].append(kw)
        for text, g in grouped.items():
            self.add_fact("fact", text, g["concepts"], g["turn"], source="migration")
        return len(grouped)

    def add_episode(self, keyword: str, text: str, turn: "int | None" = None) -> dict:
        """One fact of kind ``fact`` on an existing node (the pre-ADR-015 call).
        ``{}`` for an unknown node or empty text."""
        if self._node_map.get(self._norm(keyword)) is None:
            return {}
        return self.add_fact("fact", text, [keyword], turn)

    def add_fact_link(self, src: str, dst: str, kind: str) -> str:
        """A typed edge between two facts; "" when stored, else why not."""
        src, dst = str(src).lstrip("#"), str(dst).lstrip("#")
        if kind not in FACT_LINK_TYPES:
            return f"unknown link type {kind!r}: use {', '.join(FACT_LINK_TYPES)}"
        if src == dst or src not in self.facts or dst not in self.facts:
            return f"no fact #{dst} to link to" if dst not in self.facts else "a fact cannot link to itself"
        if (src, dst, kind) not in self.fact_links:
            self.fact_links.add((src, dst, kind))
            self._new_fact_links.add((src, dst, kind))
            self._dirty = True
        return ""

    def note_closed_by(self, pending_id: str, closer_id: str, kind: str = "closes") -> None:
        """Record which fact closed ``pending_id``: the closer lives in its project's
        graph, so it is not one of ``self.facts`` and add_fact_link would refuse it.
        Before 2026-12-09 nothing kept it: 61 closed pendings could not say who
        closed them, and a closure hint could not be measured."""
        row = (str(closer_id).lstrip("#"), str(pending_id).lstrip("#"), kind)
        if row not in self.fact_links:
            self.fact_links.add(row)
            self._new_fact_links.add(row)
            self._dirty = True

    def closed_by(self, pending_id: str) -> str:
        """The id of the fact that closed ``pending_id``, "" when none is known."""
        pid = str(pending_id).lstrip("#")
        return next((s for s, d, k in self.fact_links if d == pid and k in ("closes", "auto_closes")), "")

    def linked_to(self, dst: str, kinds, n: int = 3) -> list:
        """(fact, type) of the ACTIVE facts linking to ``dst`` with one of
        ``kinds``, newest first."""
        hits = [(self.facts[s], k) for s, d, k in self.fact_links
                if d == dst and k in kinds and self.facts.get(s, {}).get("status") == "active"]
        return sorted(hits, key=lambda h: h[0]["turn"] or 0, reverse=True)[:n]

    def note_shown(self, fid: str, n: int = 1) -> bool:
        """ADR-021 D1: count a showing of a fact by the recall. With `confirmed`
        it gives the fact's own use rate: on the real sessions of 2026-11-16 a
        fact used in another session was used again 30% of the time, one never
        used 11%, while its similarity to the message predicted nothing."""
        f = self.facts.get(str(fid).lstrip("#"))
        if not f or n <= 0:
            return False
        f["shown"] = f.get("shown", 0) + int(n)
        self._fact_conf.add(f["id"])
        self._dirty = True
        return True

    def note_used_reply(self, fid: str) -> bool:
        """One use seen in the REPLY itself (2026-12-07), apart from `confirmed`,
        which also inherits a superseded fact's count and counts #id citations:
        the evidence a fact proved itself, for a later 'verified' state."""
        f = self.facts.get(str(fid).lstrip("#"))
        if not f:
            return False
        f["used_reply"] = f.get("used_reply", 0) + 1
        self._fact_conf.add(f["id"])
        self._dirty = True
        return True

    def confirm_fact(self, fid: str, delta: int = 1) -> bool:
        """ADR-015 D8: count one use of a fact (negative = a refute, floored at
        0). The signal lives on the fact, not on the node it is indexed under."""
        f = self.facts.get(str(fid).lstrip("#"))
        if not f or not delta:
            return False
        f["confirmed"] = max(0, f.get("confirmed", 0) + int(delta))
        self._fact_conf.add(f["id"])
        self._dirty = True
        return True

    def recent_facts(self, keyword: str, n: int = 2) -> list[dict]:
        """Latest ``n`` active facts indexed under a concept, newest first."""
        eps = self.episodes.get(self._norm(keyword), [])
        return sorted(eps, key=lambda e: -e["turn"])[:n]

    def recent_episodes(self, keyword: str, n: int = 2) -> list[str]:
        """Latest ``n`` fact texts for a node, newest first (for pre_turn)."""
        return [e["text"] for e in self.recent_facts(keyword, n)]

    # ------------------------------------------------------------------
    # Mutation — node
    # ------------------------------------------------------------------

    def add_node(self, node: Node) -> None:
        # Normalize keyword on ingestion — prevents case duplicates
        node.keyword = self._norm(node.keyword)

        # Dedup: if a node with same normalized keyword already exists, merge salience
        existing = self._node_map.get(node.keyword)
        if existing:
            existing.salience = max(existing.salience, node.salience)
            existing.trust = max(existing.trust, node.trust)
            self._dirty = True
            self._dirty_nodes.add(node.keyword)   # salience may have changed
            return

        if node.vector is None:
            node.vector = _get_vector(node.keyword)

        # cap: evict lowest-salience nodes when over MAX_NODES
        if len(self.nodes) >= MAX_NODES:
            # Who goes: lowest salience, then no active fact, then fewest links,
            # then the oldest. Salience alone tied half the graph at 0 and the
            # stable sort evicted the OLDEST, well-linked or not (2026-11-24).
            with_fact = {self._norm(c) for f in self.facts.values() if f.get("status") == "active"
                         for c in f.get("concepts") or []}
            degree: dict = {}
            for lk in self.links:
                for end in (lk.source, lk.target):
                    degree[end] = degree.get(end, 0) + 1
            self.nodes.sort(key=lambda n: (n.salience, self._norm(n.keyword) in with_fact,
                                           degree.get(self._norm(n.keyword), 0), n.turn))
            evict = self.nodes[:max(1, len(self.nodes) - MAX_NODES + 1)]
            evict_kws = {n.keyword for n in evict}
            self.nodes = [n for n in self.nodes if n.keyword not in evict_kws]
            # also drop links that reference evicted nodes (track the removals)
            kept_links = []
            for lk in self.links:
                if lk.source in evict_kws or lk.target in evict_kws:
                    self._record_removed_link(lk)
                else:
                    kept_links.append(lk)
            self.links = kept_links
            for kw in evict_kws:
                self._record_removed_node(kw)
            self._rebuild_node_map()

        self.nodes.append(node)
        self._node_map[node.keyword] = node
        self._dirty = True
        self._dirty_nodes.add(node.keyword)
        self._dirty_vectors.add(node.keyword)   # new node -> new vector row
        self._removed_nodes.discard(node.keyword)

    # ------------------------------------------------------------------
    # Mutation — link
    # ------------------------------------------------------------------

    def add_link(self, link: Link) -> None:
        # Normalize source/target to match node map keys
        link.source = self._norm(link.source)
        link.target = self._norm(link.target)
        # Never create a self-link. Central guard so NO path (auto-link, store_turn,
        # semantic flash, ...) can produce e.g. `react --analogy--> react`; _norm has
        # already lowercased/trimmed, so this also catches case variants (react/React).
        if link.source == link.target:
            return
        # dedup: skip if an equivalent link already exists in either direction
        for existing in self.links:
            if (existing.source == link.source and existing.target == link.target
                    and existing.link_type == link.link_type):
                # upgrade weight if new one is stronger
                if WEIGHT_ORDER.get(link.weight, 0) > WEIGHT_ORDER.get(existing.weight, 0):
                    existing.weight = link.weight
                    self.mark_link_dirty(existing)
                return
            if (existing.source == link.target and existing.target == link.source
                    and existing.link_type == link.link_type):
                if WEIGHT_ORDER.get(link.weight, 0) > WEIGHT_ORDER.get(existing.weight, 0):
                    existing.weight = link.weight
                    self.mark_link_dirty(existing)
                return
        self.links.append(link)
        self._dirty = True
        self.mark_link_dirty(link)

    def remove_link(self, link: Link) -> None:
        self.links.remove(link)
        self._record_removed_link(link)

    @staticmethod
    def _hebbian_weight(count: int) -> Weight:
        if count >= HEBBIAN_UPGRADE_STRONG:
            return "strong"
        if count >= HEBBIAN_UPGRADE_MEDIUM:
            return "medium"
        return "tangential"

    def link_cooccurring(self, keywords, turn: int) -> int:
        """Wire together the keywords of one turn that have no link yet.

        Without this a concept was connected only by the links the model
        remembered to write — measured on a fresh install: 4 turns, 14 nodes,
        0 links. Then a query landing on `focus` never reached `primeng`, stored
        in the same turn and carrying the fact.

        Tangential (2026-11-19, medium before): a pair named together once is
        a coincidence, not a link. It expires after TANGENTIAL_EXPIRY_TURNS
        turns in which neither concept is used, and `reinforce_coactivation`
        promotes it to medium when the pair comes back together. Recall finds
        facts directly since ADR-015, so the node walk this was written for no
        longer needs every pair; and the links were 2131 of 2233, rendered
        inside the recall budget and dropped by the hook: a replay of 1359 real
        messages without them lost no fact and gained 13, shown in full. No
        salience bonus: being named together is paid by the mention itself.
        Returns how many links were added."""
        kws = []
        for k in keywords:
            n = self._norm(k)
            if self.get_node(n) is not None and n not in kws:
                kws.append(n)
        linked = {frozenset((lk.source, lk.target)) for lk in self.links}
        added = 0
        for i, a in enumerate(kws):
            for b in kws[i + 1:]:
                if frozenset((a, b)) in linked:
                    continue
                self.add_link(Link(source=a, target=b, link_type="deepening",
                                   weight="tangential", rationale="same turn",
                                   created_turn=turn, last_active_turn=turn))
                linked.add(frozenset((a, b)))
                added += 1
        return added

    def link_isolated_by_facts(self, turn: int) -> int:
        """Give every concept with no link one link to the concept it shares the
        most active facts with (ties: the better-connected one). Returns how many.

        2026-11-24: 345 of 1005 live concepts had no link, out of the graph walk;
        197 share a fact with another concept, a relation the model wrote. The
        nearest vector was measured and rejected: `sed -> java` at cos 0.90.
        Tangential like a same-turn pair; as a last link it never expires."""
        degree: dict = {}
        for lk in self.links:
            if lk.link_type != "drift" and lk.source != lk.target:
                for end in (lk.source, lk.target):
                    degree[end] = degree.get(end, 0) + 1
        nodes = {self._norm(nd.keyword) for nd in self.nodes}   # links are normalized, loaded nodes may not be
        isolated = {k for k in nodes if not degree.get(k)}
        if not isolated:
            return 0
        shared: dict = {}
        for f in self.facts.values():
            if f.get("status") != "active":
                continue
            cs = [c for c in {self._norm(c) for c in f.get("concepts") or []} if c in nodes]
            for a in cs:
                if a in isolated:
                    for b in cs:
                        if b != a:
                            shared.setdefault(a, {})[b] = shared.get(a, {}).get(b, 0) + 1
        added = 0
        for a in sorted(shared):
            if degree.get(a):            # linked by an earlier pick in this pass
                continue
            c = shared[a]
            b = max(sorted(c), key=lambda x: (c[x], degree.get(x, 0)))
            self.add_link(Link(source=a, target=b, link_type="deepening",
                               weight="tangential", rationale="same fact",
                               created_turn=turn, last_active_turn=turn))
            for end in (a, b):
                degree[end] = degree.get(end, 0) + 1
            added += 1
        return added

    def reinforce_coactivation(self, keywords, turn: int | None = None) -> list[Link]:
        """Hebbian reinforcement (E2.1): 'neurons that fire together wire together'.

        For every EXISTING link whose both endpoints are among ``keywords`` (the
        keywords co-active this turn), bump ``co_activation_count`` — at most once
        per HEBBIAN_COOLDOWN turns per link, so a single chatty turn or rapid
        repeats can't inflate it — and promote the link weight monotonically at
        the thresholds. Only reinforces links that already exist (creating links
        stays with auto-link). Returns the links whose weight was upgraded."""
        turn = self.turn_count if turn is None else turn
        active = {self._norm(k) for k in keywords}
        if len(active) < 2:
            return []
        upgraded: list[Link] = []
        for lk in self.links:
            if lk.source not in active or lk.target not in active:
                continue
            key = self._link_key(lk)
            last = self._coact_cooldown.get(key)
            if last is not None and turn - last < HEBBIAN_COOLDOWN:
                continue
            lk.co_activation_count += 1
            self._coact_cooldown[key] = turn
            new_weight = self._hebbian_weight(lk.co_activation_count)
            if WEIGHT_ORDER.get(new_weight, 0) > WEIGHT_ORDER.get(lk.weight, 0):
                lk.weight = new_weight
                upgraded.append(lk)
            self.mark_link_dirty(lk)   # count changed → must be persisted
        return upgraded

    def form_drift_link(self, source: str, target: str, target_context: str,
                        turn: int | None = None) -> "Link | None":
        """Form (or gently reinforce) an implicit cross-context drift link (E3.1):
        ``source`` (this context) ↔ ``target`` which lives in ``target_context`` —
        an association discovered without an explicit rationale. Born tangential,
        at most once per DRIFT_COOLDOWN turns, and it reuses the Hebbian counter so
        a bridge noticed repeatedly strengthens. Caller must pass a *visited*
        ``target_context``. Returns the link, or None on cooldown / invalid input."""
        source = self._norm(source)
        target = self._norm(target)
        if not source or not target or not target_context:
            return None
        if source == target and target_context is None:   # never a real self-drift
            return None
        turn = self.turn_count if turn is None else turn
        key = (source, target, target_context)
        last = self._drift_cooldown.get(key)
        if last is not None and turn - last < DRIFT_COOLDOWN:
            return None
        self._drift_cooldown[key] = turn
        for lk in self.links:
            if (lk.link_type == "drift" and lk.source == source
                    and lk.target == target and lk.target_context == target_context):
                lk.co_activation_count += 1
                lk.inactive_turns = 0
                lk.last_active_turn = turn
                new_weight = self._hebbian_weight(lk.co_activation_count)
                if WEIGHT_ORDER.get(new_weight, 0) > WEIGHT_ORDER.get(lk.weight, 0):
                    lk.weight = new_weight
                self.mark_link_dirty(lk)
                return lk
        lk = Link(source=source, target=target, link_type="drift", weight="tangential",
                  rationale="", created_turn=turn, last_active_turn=turn,
                  co_activation_count=1, target_context=target_context)
        self.links.append(lk)
        self._dirty = True
        self.mark_link_dirty(lk)
        return lk

    def drift_links(self) -> list["Link"]:
        """All active cross-context drift links (E3.1/E3.2)."""
        return [lk for lk in self.links if lk.link_type == "drift"]

    # ------------------------------------------------------------------
    # Sleep-mode / pre-staging (E3.3 / E3.4)
    # ------------------------------------------------------------------

    def sleep_maybe(self, now: "float | None" = None,
                    idle_threshold: float = SLEEP_IDLE_SECONDS,
                    do_consolidate: bool = False) -> "dict | None":
        """If this graph was loaded after being idle > idle_threshold, run
        sleep-mode: optionally consolidate (merge near-dupes + drop orphans).
        Returns a summary, or None if not idle / no last-active timestamp. This is the
        "consolidate at startup if inactive" fallback when no scheduler drives it."""
        now = time.time() if now is None else now
        if self._loaded_ts is None or (now - self._loaded_ts) <= idle_threshold:
            return None
        actions = 0
        if do_consolidate:
            actions = len(self.consolidate(drop_orphans=True))
        # The pre-staged 🧠 stimulus was parked on 2026-11-14 (PARCHEGGIO.md).
        return {"consolidated": do_consolidate, "actions": actions}

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def get_active_links(self) -> list[Link]:
        # Drift links are cross-context and surface only on deep get_context (E3.2),
        # never in the normal active-links view.
        return [lk for lk in self.links
                if lk.weight in ("strong", "medium") and lk.link_type != "drift"]

    def top_links(self, n: int = 5) -> list[Link]:
        active = self.get_active_links()
        return sorted(
            active,
            key=lambda lk: (WEIGHT_ORDER[lk.weight], -lk.inactive_turns),
            reverse=True,
        )[:n]

    def spreading_activation(self, seeds, k: int = 2, decay: float = 0.5,
                             min_activation: float = 0.01) -> list[tuple[str, float]]:
        """Spread activation from ``seeds`` along links, k hops out (E2.3).

        Each hop's contribution is ``activation × link_strength × salience_factor ×
        decay``: link_strength comes from the (Hebbian-promoted, E2.1) weight, the
        salience_factor makes salient nodes act as activation hubs, and ``decay``
        (<1) plus small ``k`` keep it from flooding. Returns the reached NON-seed
        nodes ranked by accumulated activation — the top one is the associative
        stimulus, surfacing even without a direct vector match. Pure graph walk."""
        seed_set = {self._norm(s) for s in seeds}
        seed_set = {s for s in seed_set if self.get_node(s) is not None}
        if not seed_set:
            return []
        max_sal = max((nd.salience for nd in self.nodes), default=0) or 1
        adj: dict[str, list[tuple[str, str]]] = {}
        for lk in self.links:
            if lk.link_type == "drift":
                continue   # drift targets live in another context — not this graph's walk
            adj.setdefault(lk.source, []).append((lk.target, lk.weight))
            adj.setdefault(lk.target, []).append((lk.source, lk.weight))

        activation = {s: 1.0 for s in seed_set}
        frontier = dict(activation)
        for _hop in range(k):
            nxt: dict[str, float] = {}
            for src, act in frontier.items():
                for other, weight in adj.get(src, ()):
                    strength = WEIGHT_ORDER.get(weight, 0) / 3.0
                    nd = self.get_node(other)
                    if nd is None or strength == 0:
                        continue
                    contrib = act * strength * (1.0 + nd.salience / max_sal) * decay
                    if contrib < min_activation:
                        continue
                    activation[other] = activation.get(other, 0.0) + contrib
                    nxt[other] = nxt.get(other, 0.0) + contrib
            frontier = nxt
            if not frontier:
                break
        out = [(kw, round(a, 4)) for kw, a in activation.items() if kw not in seed_set]
        out.sort(key=lambda x: -x[1])
        return out

    # ------------------------------------------------------------------
    # Decay / pruning
    # ------------------------------------------------------------------

    def expired_tangential(self) -> list:
        """Links che prune_tangential rimuoverebbe ORA (read-only — F4 dry_run).

        A node's LAST link never expires (2026-11-24): expiry left 344 of 1000
        concepts with no link at all, and a concept with no link is out of the
        graph walk. An expired link goes only while both its ends keep another
        one. Drift links (cross-context) are neither protected nor counted."""
        degree: dict = {}
        for lk in self.links:
            if lk.link_type != "drift":
                for end in (lk.source, lk.target):
                    degree[end] = degree.get(end, 0) + 1
        out = []
        for lk in self.links:
            # Drift links are the noisiest, so they expire faster (E3.1).
            expiry = DRIFT_EXPIRY_TURNS if lk.link_type == "drift" else TANGENTIAL_EXPIRY_TURNS
            if not (lk.weight == "tangential" and lk.inactive_turns > expiry):
                continue
            if lk.link_type != "drift":
                if degree.get(lk.source, 0) < 2 or degree.get(lk.target, 0) < 2:
                    continue
                degree[lk.source] -= 1
                degree[lk.target] -= 1
            out.append(lk)
        return out

    def prune_tangential(self) -> int:
        removed_links = self.expired_tangential()
        doomed = {id(lk) for lk in removed_links}
        self.links = [lk for lk in self.links if id(lk) not in doomed]
        removed = len(removed_links)
        if removed:
            for lk in removed_links:
                self._record_removed_link(lk)
            self.pruned_count += removed
            self._dirty = True
        return removed

    def increment_inactivity(self, active_sources: set[str]) -> None:
        # Compare on NORMALIZED keys (fix 2026-08-25): links and nodes are stored
        # normalized (_norm in add_link/add_node) but active_sources arrived raw
        # from set(keywords), and curation deliberately preserves surface case —
        # a "Spring" keyword used every turn never reset its own links, which
        # expired anyway. Same normalization as reinforce_coactivation.
        active = {self._norm(k) for k in active_sources}
        # A1 (Piano 05, closes the T12/Fase 2 residual): only the links that are
        # ACTIVE this turn get persisted (their last_active_turn changes). The
        # in-memory ``inactive_turns`` of every other link still ticks up — the
        # runtime logic (prune, ordering, orphan drop) relies on it — but the
        # stored value is now derived at load time as
        # ``turn_count - last_active_turn`` (an invariant this loop preserves),
        # so inactive links no longer need an O(total links) re-upsert per turn.
        # On Turso Cloud that was O(L) network rows per turn.
        for lk in self.links:
            if lk.source in active or lk.target in active:
                lk.inactive_turns = 0
                lk.last_active_turn = self.turn_count
                self._dirty_links.add(self._link_key(lk))
            else:
                lk.inactive_turns += 1   # in-memory only; derived on load
        for nd in self.nodes:
            if nd.keyword not in active and nd.salience > 0:
                if (self.turn_count - nd.turn) > SALIENCE_DECAY_THRESHOLD:
                    nd.salience = max(0, nd.salience - SALIENCE_DECAY_AMOUNT)
                    self._dirty_nodes.add(nd.keyword)   # only decayed nodes
        self._dirty = True

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def export(self) -> dict[str, Any]:
        return {
            "session_id":   self.session_id,
            "turn_count":   self.turn_count,
            "nodes":        [{k: v for k, v in nd.__dict__.items() if k != "vector"} for nd in self.nodes],
            "links":        [lk.__dict__ for lk in self.links],
            "episodes":     self.episodes,   # keyword -> [{turn, text, id}]: the active facts, by concept
            "facts":        list(self.facts.values()),   # every fact, superseded ones included
            "pruned_count": self.pruned_count,
        }

    # ------------------------------------------------------------------
    # Persistence — SQLite
    # ------------------------------------------------------------------

    # -- row builders -------------------------------------------------------

    def _node_row(self, nd: Node, context: str) -> tuple:
        return (context, nd.keyword, nd.turn, nd.topic, nd.domain, nd.sentiment, nd.salience,
                json.dumps(nd.entities or []), json.dumps(nd.tags or []),
                json.dumps(nd.references or []), nd.trust, owner_identity(), current_space())

    def _link_row(self, lk: Link, context: str) -> tuple:
        return (context, lk.source, lk.target, lk.link_type, lk.weight, lk.rationale,
                lk.created_turn, lk.last_active_turn, lk.inactive_turns,
                lk.co_activation_count, lk.target_context, owner_identity(), current_space())

    def _write_refs(self, conn, node_set, context: str) -> None:
        """G2 — refs come righe proprie: INSERT OR IGNORE su chiave naturale
        (context, keyword, path, project_id, by). Append di due writer = righe
        diverse, nessun clobber. Il blob JSON nodes.refs resta come legacy."""
        rows = [(context, nd.keyword, r.get("path", ""), r.get("project_id", ""),
                 r.get("by", ""))
                for nd in node_set for r in (nd.references or [])
                if isinstance(r, dict) and r.get("path")]
        if rows:
            conn.executemany(
                "INSERT OR IGNORE INTO refs (context, keyword, path, project_id, by) "
                "VALUES (?,?,?,?,?)", rows)

    def _vec_row(self, nd: Node, context: str) -> tuple:
        vec = nd.vector if nd.vector is not None else _get_vector(nd.keyword)
        return (context, nd.keyword, pack_vector(vec), VECTOR_DIM)

    @staticmethod
    def _table_cols(conn, table: str) -> set:
        return {c[1] for c in conn.execute(f"PRAGMA table_info({table})").fetchall()}

    def _ensure_schema(self, conn, context: str) -> None:
        """Idempotently migrate an existing store to the context-aware schema:
        add the ``context`` column, swap single-column unique indexes for
        composite ``(context, ...)`` ones, and rebuild ``node_vectors`` whose
        primary key must become ``(context, keyword)``.

        Legacy rows (written before contexts existed, or by an older version)
        are backfilled with ``context`` — for a local per-file store that is
        exactly this file's context; for a fresh shared remote DB there are no
        such rows. Runs once per process (gated by ``_schema_ready``)."""
        # nodes: add context, composite unique index. When the column is
        # missing the store predates contexts — a local single-context file —
        # so ALL its rows belong to this context and are stamped accordingly
        # (ALTER's DEFAULT 'default' would otherwise mislabel a non-default file).
        # When the column already exists (remote shared store, or an already
        # migrated file) rows carry their own contexts and must NOT be rewritten.
        if "context" not in self._table_cols(conn, "nodes"):
            conn.execute("ALTER TABLE nodes ADD COLUMN context TEXT DEFAULT 'default'")
            conn.execute("UPDATE nodes SET context=?", (context,))
        conn.execute("DROP INDEX IF EXISTS idx_nodes_keyword")
        self._create_unique(conn, "idx_nodes_ctx_kw", "nodes", "context, keyword",
                            dedupe_group="context, keyword")

        # links: same one-context-per-legacy-file backfill rule
        if "context" not in self._table_cols(conn, "links"):
            conn.execute("ALTER TABLE links ADD COLUMN context TEXT DEFAULT 'default'")
            conn.execute("UPDATE links SET context=?", (context,))
        # E2.1: Hebbian counter column (older stores lack it)
        if "co_activation_count" not in self._table_cols(conn, "links"):
            conn.execute("ALTER TABLE links ADD COLUMN co_activation_count INTEGER DEFAULT 0")
        # E3.1: drift link target-context column (older stores lack it)
        if "target_context" not in self._table_cols(conn, "links"):
            conn.execute("ALTER TABLE links ADD COLUMN target_context TEXT")
        conn.execute("DROP INDEX IF EXISTS idx_links_unique")
        self._create_unique(conn, "idx_links_ctx", "links",
                            "context, source, target, link_type",
                            dedupe_group="context, source, target, link_type")

        # node_vectors: primary key must become (context, keyword) -> rebuild
        if "context" not in self._table_cols(conn, "node_vectors"):
            conn.execute("ALTER TABLE node_vectors RENAME TO node_vectors_legacy")
            conn.execute("""CREATE TABLE node_vectors (
                context   TEXT NOT NULL DEFAULT 'default',
                keyword   TEXT NOT NULL,
                embedding BLOB NOT NULL,
                dim       INTEGER NOT NULL,
                PRIMARY KEY (context, keyword))""")
            conn.execute("INSERT OR IGNORE INTO node_vectors (context, keyword, embedding, dim) "
                         "SELECT ?, keyword, embedding, dim FROM node_vectors_legacy", (context,))
            conn.execute("DROP TABLE node_vectors_legacy")
        # ADR-013 4a: who wrote each row, and in which space. A local file is
        # one user's by construction, so its existing rows are stamped with
        # that user. A shared remote store is not: inventing an author for
        # rows written before this column existed would be false, so they stay
        # '' (unknown). New rows always carry both (see the upserts).
        for table in ("nodes", "links", "episodes"):
            # Each column on its own: a run cut between the two ALTERs must
            # not leave `space` missing for good, or every INSERT fails.
            missing = [c for c in ("owner", "space") if c not in self._table_cols(conn, table)]
            for col in missing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT DEFAULT ''")
            if missing and not _db.REMOTE_TURSO:
                conn.execute(f"UPDATE {table} SET owner=?, space=?",
                             (owner_identity(), current_space()))
        # ADR-015 D8: how many times a fact was used (shown then cited, superseded
        # or confirmed). Its own ALTER: a store from before it reads 0.
        if self._table_cols(conn, "facts") and "confirmed" not in self._table_cols(conn, "facts"):
            conn.execute("ALTER TABLE facts ADD COLUMN confirmed INTEGER NOT NULL DEFAULT 0")
        # How many times the recall showed it (ADR-021 D1, 2026-11-16), same rule.
        if self._table_cols(conn, "facts") and "shown" not in self._table_cols(conn, "facts"):
            conn.execute("ALTER TABLE facts ADD COLUMN shown INTEGER NOT NULL DEFAULT 0")
        # The gist (2026-11-12), same rule: an older store reads ''.
        if self._table_cols(conn, "facts") and "gist" not in self._table_cols(conn, "facts"):
            conn.execute("ALTER TABLE facts ADD COLUMN gist TEXT NOT NULL DEFAULT ''")
        # The situation (2026-12-07), same rule.
        if self._table_cols(conn, "facts") and "situation" not in self._table_cols(conn, "facts"):
            conn.execute("ALTER TABLE facts ADD COLUMN situation TEXT NOT NULL DEFAULT ''")
        # Uses seen in the reply alone (2026-12-07), same rule.
        if self._table_cols(conn, "facts") and "used_reply" not in self._table_cols(conn, "facts"):
            conn.execute("ALTER TABLE facts ADD COLUMN used_reply INTEGER NOT NULL DEFAULT 0")

    @staticmethod
    def _create_unique(conn, name: str, table: str, cols: str, *, dedupe_group: str) -> None:
        """Create a UNIQUE index, deduping pre-existing conflicting rows first."""
        try:
            conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON {table}({cols})")
        except Exception:
            conn.execute(f"DELETE FROM {table} WHERE id NOT IN "
                         f"(SELECT MIN(id) FROM {table} GROUP BY {dedupe_group})")
            conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON {table}({cols})")

    # ------------------------------------------------------------------
    # Consolidation (E1.2) — merge near-duplicates, archive to _graveyard
    # ------------------------------------------------------------------

    def consolidate(self, sim_threshold: float = CONSOLIDATE_SIM_THRESHOLD,
                    protect_salience: "int | None" = None,
                    turn: "int | None" = None,
                    drop_orphans: bool = False,
                    orphan_salience: int = ORPHAN_SALIENCE,
                    orphan_inactive: int = ORPHAN_INACTIVE_TURNS,
                    max_drop_fraction: "float | None" = 0.2) -> list[dict]:
        """Merge near-duplicate nodes (cosine > sim_threshold) into a survivor.

        Survivor = shorter keyword (tie -> higher salience). Salience is summed,
        links are rewired+deduped, self-loops dropped, and the absorbed node is
        archived into ``self._graveyard`` (recoverable). Nodes whose salience is
        >= protect_salience are never absorbed (preserve what matters). Idempotent:
        a second call after the duplicates are gone is a no-op. Returns a report.
        """
        from itertools import combinations
        report: list[dict] = []
        turn = self.turn_count if turn is None else turn
        guard = 0
        merged_any = True
        while merged_any and guard < 10000:
            merged_any = False
            guard += 1
            nodes = [n for n in self.nodes if n.vector is not None]
            # Early termination (P1 #7): with <2 candidates no pair can merge, and
            # if every node is protected nothing is absorbable — skip the whole
            # O(N^2) pair scan (common on the auto-consolidate / sleep path).
            if len(nodes) < 2:
                break
            # C2 — trust-aware: un nodo confermato vale salience + trust, quindi
            # un nodo poco saliente ma fidato non viene assorbito/droppato.
            if protect_salience is not None and all(
                    n.salience + n.trust >= protect_salience for n in nodes):
                break
            found = None
            for a, b in combinations(nodes, 2):
                sim = _cos(a.vector, b.vector)
                if sim <= sim_threshold or distinct_names(a.keyword, b.keyword):
                    continue
                if (len(a.keyword), -a.salience) <= (len(b.keyword), -b.salience):
                    survivor, absorbed = a, b
                else:
                    survivor, absorbed = b, a
                if protect_salience is not None and (
                        absorbed.salience + absorbed.trust >= protect_salience):
                    continue
                found = (survivor, absorbed, sim)
                break
            if found:
                self._merge_into(*found, turn, report)
                merged_any = True
        if drop_orphans:
            self._drop_orphans(orphan_salience, orphan_inactive, turn, report,
                               max_fraction=max_drop_fraction)
        if report:
            # merge rewrites node/link identity in bulk -> reconcile on next save
            self.mark_full_rewrite()
        return report

    def _merge_into(self, survivor: Node, absorbed: Node, sim: "float | None",
                    turn: int, report: list[dict]) -> None:
        """The one merge: consolidate and the `merge` tool (``sim`` None) both end here."""
        from neuron.project import merge_refs
        survivor.salience += absorbed.salience
        survivor.trust = max(survivor.trust, absorbed.trust)
        survivor.topic = survivor.topic or absorbed.topic
        survivor.tags = list(dict.fromkeys((survivor.tags or []) + (absorbed.tags or [])))
        survivor.entities = list(dict.fromkeys((survivor.entities or []) + (absorbed.entities or [])))
        survivor.references = merge_refs(survivor.references, absorbed.references)
        a, s = absorbed.keyword, survivor.keyword
        for lk in self.links:
            if lk.source == a:
                lk.source = s
            if lk.target == a:
                lk.target = s
        # drop self-loops, then dedup links by natural key
        seen: set = set()
        uniq: list = []
        for lk in self.links:
            if lk.source == lk.target:
                continue
            key = self._link_key(lk)
            if key not in seen:
                seen.add(key)
                uniq.append(lk)
        self.links = uniq
        self._move_concept(a, s)   # the absorbed node's facts follow it (until 6.9 they were deleted)
        self._graveyard.append({
            "keyword": a, "salience": absorbed.salience, "domain": absorbed.domain,
            "reason": f"merged into {s}" + ("" if sim is None else f" (cos={round(sim, 3)})"),
            "turn": turn,
        })
        self.nodes = [n for n in self.nodes if n.keyword != a]
        self._rebuild_node_map()
        self.mark_node_dirty(s)
        report.append({"kept": s, "absorbed": a, "cos": None if sim is None else round(sim, 3)})

    def _drop_orphans(self, orphan_salience: int, inactive_turns: int,
                      turn: int, report: list[dict],
                      max_fraction: "float | None" = None) -> None:
        """Archive low-salience nodes with no *active* link (E1.3). A node is an
        orphan if salience < orphan_salience AND it has no incident link, or all
        its incident links have been inactive for >= inactive_turns. Archived to
        _graveyard; its dangling links are dropped too.

        The graveyard keeps keyword, salience and domain — NOT topic or links —
        so a drop is only as recoverable as a backup. The node's facts are not
        touched (ADR-015): they stay indexed under the keyword. And on a real
        graph most nodes sit at salience 0 with links long inactive: 2026-09-12
        one call archived 255 of 296 nodes. ``max_fraction`` refuses a drop
        above ``max(10, fraction * nodes)`` and says so in the report, instead
        of doing it; the caller passes None to mean it."""
        incident: dict[str, list[int]] = {}
        for lk in self.links:
            incident.setdefault(lk.source, []).append(lk.inactive_turns)
            incident.setdefault(lk.target, []).append(lk.inactive_turns)
        drop: set[str] = set()
        for nd in self.nodes:
            if nd.salience + nd.trust >= orphan_salience:   # C2: trust protegge
                continue
            inc = incident.get(nd.keyword)
            if not inc or min(inc) >= inactive_turns:
                drop.add(nd.keyword)
        if not drop:
            return
        if max_fraction is not None and len(drop) > max(10, max_fraction * len(self.nodes)):
            report.append({"refused_drop": len(drop), "of": len(self.nodes),
                           "reason": f"would archive {len(drop)}/{len(self.nodes)} nodes; "
                                     "pass confirm_mass_drop=true to mean it (a backup is taken first)"})
            return
        for kw in drop:
            nd = self._node_map.get(kw)
            self._graveyard.append({
                "keyword": kw, "salience": nd.salience if nd else 0,
                "domain": nd.domain if nd else "",
                "reason": f"orphan drop (salience<{orphan_salience}, inactive>={inactive_turns})",
                "turn": turn,
            })
            report.append({"dropped": kw, "salience": nd.salience if nd else 0})
        self.links = [lk for lk in self.links if lk.source not in drop and lk.target not in drop]
        self.nodes = [nd for nd in self.nodes if nd.keyword not in drop]
        self._rebuild_node_map()

    def drop_dangling_links(self) -> int:
        """Remove the links with an end that is no node of this graph.

        A copy of nodes between contexts (26/11) carried their links and not
        every node: 38 links pointed at nothing, and a walk could not cross
        them. Drift links are left alone: their far end lives in another
        context. Returns how many went; the next save deletes exactly those."""
        nodes = {self._norm(nd.keyword) for nd in self.nodes}
        gone = [lk for lk in self.links if lk.link_type != "drift"
                and not {self._norm(lk.source), self._norm(lk.target)} <= nodes]
        for lk in gone:
            self.remove_link(lk)
        return len(gone)

    def drop_seed_nodes(self, seed_topics: dict[str, str]) -> list[str]:
        """Remove the nodes an old warm start copied from the seed DB, untouched since.

        The seed is Neuron's own manual (`store_turn`, `dedup`, `consolidate`...).
        Copied into the graph it answered every search in place of the user's
        concepts. ``seed_topics`` maps normalized keyword → topic as shipped.

        A node goes only if it is still exactly what the seed shipped: same
        topic (store_turn overwrites it), no episode, no link made after turn 0
        (every seed link sits at turn 0). A seed concept the user actually
        worked with stays; the seed links around it go. Returns the dropped
        keywords; the next save deletes exactly those rows (targeted, never the
        diff-delete that could take another writer's rows with it)."""
        norm = self._norm
        touched = {norm(k) for k, eps in self.episodes.items() if eps}
        touched |= {norm(e) for lk in self.links if lk.created_turn
                    for e in (lk.source, lk.target)}
        drop = {norm(nd.keyword) for nd in self.nodes
                if seed_topics.get(norm(nd.keyword)) == nd.topic
                and norm(nd.keyword) not in touched}
        if not drop:
            return []
        for lk in [lk for lk in self.links
                   if norm(lk.source) in drop or norm(lk.target) in drop]:
            self.remove_link(lk)
        for nd in [nd for nd in self.nodes if norm(nd.keyword) in drop]:
            self.nodes.remove(nd)
            # Raw spelling, not _record_removed_node: the row is keyed by the
            # keyword as stored ("Neuron"), and the targeted DELETE is exact.
            self._removed_nodes.add(nd.keyword)
            self._session_cache.pop(norm(nd.keyword), None)
        self._dirty = True
        self._rebuild_node_map()
        return sorted(drop)

    # ------------------------------------------------------------------
    # L3: Graveyard — long-term memory (reactivation + decay)
    # ------------------------------------------------------------------

    def load_graveyard(self, path: str, context: str) -> list[dict]:
        """Load graveyard entries from DB for this context."""
        conn = _db.connect(path)
        try:
            rows = conn.execute(
                "SELECT keyword, salience, domain, reason, turn "
                "FROM _graveyard WHERE context=? ORDER BY salience DESC",
                (context,)).fetchall()
        except Exception:
            return []
        finally:
            conn.close()
        return [{"keyword": r[0], "salience": r[1], "domain": r[2],
                 "reason": r[3], "turn": r[4]} for r in rows]

    def reactivate_from_graveyard(self, keyword: str, path: str, context: str,
                                  base_salience: int = 3) -> "Node | None":
        """Re-add a graveyard node to the active graph with base salience.
        Returns the new Node, or None if keyword not found in graveyard."""
        entries = self.load_graveyard(path, context)
        entry = next((e for e in entries if e["keyword"] == keyword), None)
        if not entry:
            return None
        # Check if already in active graph
        existing = self.get_node(keyword)
        if existing:
            existing.salience = max(existing.salience, base_salience)
            self.mark_node_dirty(keyword)
            return existing
        # Create new node from graveyard data
        from neuron.models import Node as _Node
        nd = _Node(keyword=keyword, turn=self.turn_count,
                   domain=entry.get("domain", "general"),
                   topic="", sentiment="neutral", salience=base_salience)
        self.add_node(nd)
        # Remove from graveyard
        conn = _db.connect(path)
        try:
            conn.execute("DELETE FROM _graveyard WHERE context=? AND keyword=?",
                         (context, keyword))
            conn.commit()
        finally:
            conn.close()
        return nd

    def decay_graveyard(self, path: str, context: str, amount: int = 1) -> int:
        """Decay salience of all graveyard entries by `amount`. Returns count of entries pruned (salience hit 0)."""
        conn = _db.connect(path)
        try:
            conn.execute("UPDATE _graveyard SET salience = MAX(0, salience - ?) "
                         "WHERE context=?", (amount, context))
            pruned = conn.execute(
                "DELETE FROM _graveyard WHERE context=? AND salience <= 0",
                (context,)).rowcount
            conn.commit()
            return pruned
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Per-user session-state sidecar (T11 P1)
    # ------------------------------------------------------------------
    # On a shared remote Turso store the graph (nodes/links/vectors) is shared,
    # but each user's session working-state (turn counter,
    # last-topic, ...) is personal and must NOT go in the store's global meta.
    # It lives in a small local JSON file next to where the local graph file
    # would sit — the graphs dir is already per-user, like ``_cross_links.json``.

    @staticmethod
    def _session_sidecar_path(path: str, context: str) -> str:
        base, _ext = os.path.splitext(path)
        return base + ".session.json"

    def _save_session_sidecar(self, path: str, context: str, data: dict) -> None:
        sp = self._session_sidecar_path(path, context)
        try:
            d = os.path.dirname(sp)
            if d:
                os.makedirs(d, exist_ok=True)
            with open(sp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except OSError:
            pass

    def _load_session_sidecar(self, path: str, context: str) -> dict:
        sp = self._session_sidecar_path(path, context)
        try:
            with open(sp, encoding="utf-8") as f:
                loaded = json.load(f)
            return loaded if isinstance(loaded, dict) else {}
        except (OSError, json.JSONDecodeError, ValueError):
            return {}

    def _create_store_schema(self, conn, context: str) -> None:
        """Create/migrate the store schema (tables + indexes). Idempotent — safe to
        run repeatedly. Shared by ``save_sqlite`` (lazy, once per process) and by the
        one-shot cloud initializer ``ensure_schema`` so a shared Turso Cloud DB can
        be migrated ONCE up front instead of racing across clients on first write
        (P4)."""
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS nodes (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                context TEXT DEFAULT 'default',
                keyword TEXT, turn INTEGER, topic TEXT,
                domain  TEXT, sentiment TEXT, salience INTEGER,
                entities TEXT DEFAULT '[]',
                tags     TEXT DEFAULT '[]',
                refs     TEXT DEFAULT '[]',
                trust    REAL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS node_vectors (
                context   TEXT NOT NULL DEFAULT 'default',
                keyword   TEXT NOT NULL,
                embedding BLOB NOT NULL,
                dim       INTEGER NOT NULL,
                PRIMARY KEY (context, keyword));
            CREATE TABLE IF NOT EXISTS links (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                context          TEXT DEFAULT 'default',
                source           TEXT, target TEXT, link_type TEXT, weight TEXT,
                rationale        TEXT, created_turn INTEGER,
                last_active_turn INTEGER, inactive_turns INTEGER,
                co_activation_count INTEGER DEFAULT 0,
                target_context   TEXT);
            CREATE TABLE IF NOT EXISTS _graveyard (
                context TEXT, keyword TEXT, salience INTEGER, domain TEXT,
                reason TEXT, turn INTEGER);
            CREATE TABLE IF NOT EXISTS refs (
                context    TEXT NOT NULL DEFAULT 'default',
                keyword    TEXT NOT NULL,
                path       TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT '',
                by         TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (context, keyword, path, project_id, by));
            CREATE TABLE IF NOT EXISTS episodes (
                context TEXT NOT NULL DEFAULT 'default',
                keyword TEXT NOT NULL,
                turn    INTEGER NOT NULL,
                text    TEXT NOT NULL,
                PRIMARY KEY (context, keyword, turn));
            CREATE TABLE IF NOT EXISTS facts (
                context    TEXT NOT NULL DEFAULT 'default',
                id         TEXT NOT NULL,
                kind       TEXT NOT NULL,
                text       TEXT NOT NULL,
                turn       INTEGER,
                created_at TEXT NOT NULL,
                source     TEXT NOT NULL,
                supersedes TEXT,
                status     TEXT NOT NULL DEFAULT 'active',
                owner      TEXT DEFAULT '',
                space      TEXT DEFAULT '',
                confirmed  INTEGER NOT NULL DEFAULT 0,
                gist       TEXT NOT NULL DEFAULT '',
                shown      INTEGER NOT NULL DEFAULT 0,
                situation  TEXT NOT NULL DEFAULT '',
                used_reply INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (context, id));
            CREATE TABLE IF NOT EXISTS fact_concepts (
                context TEXT NOT NULL DEFAULT 'default',
                fact_id TEXT NOT NULL,
                keyword TEXT NOT NULL,
                PRIMARY KEY (context, fact_id, keyword));
            CREATE INDEX IF NOT EXISTS idx_fact_concepts_kw ON fact_concepts(context, keyword);
            CREATE TABLE IF NOT EXISTS fact_links (
                context TEXT NOT NULL DEFAULT 'default',
                src     TEXT NOT NULL,
                dst     TEXT NOT NULL,
                type    TEXT NOT NULL,
                PRIMARY KEY (context, src, dst, type));
            CREATE INDEX IF NOT EXISTS idx_links_source ON links(source);
            CREATE INDEX IF NOT EXISTS idx_links_target ON links(target);
            CREATE INDEX IF NOT EXISTS idx_links_turn   ON links(created_turn);
        """)
        # Migration: add legacy JSON columns if missing
        for col in ("entities", "tags", "refs"):
            try:
                conn.execute(f"ALTER TABLE nodes ADD COLUMN {col} TEXT DEFAULT '[]'")
            except Exception:
                pass
        try:   # B2 migration
            conn.execute("ALTER TABLE nodes ADD COLUMN trust REAL DEFAULT 0")
        except Exception:
            pass
        # Migration: context column + composite unique indexes + node_vectors PK
        self._ensure_schema(conn, context)

    def ensure_schema(self, path: str = "", context: str = "default") -> None:
        """Connect and create/migrate the store schema, then close. For a ONE-SHOT
        cloud initialization (scripts/init_cloud.py) run once before multiple
        writers connect, so lazy per-client migration never races on a fresh shared
        DB (P4). ``path`` is ignored on the remote tier (the store is the cloud DB)."""
        conn = _db.connect(path)
        try:
            self._create_store_schema(conn, context)
            conn.commit()
        finally:
            conn.close()

    def save_sqlite(self, path: str, *, context: str = "default", force: bool = False) -> None:
        """Persist to SQLite/Turso, scoped to ``context``. Skips the write
        entirely if the graph is not dirty (unless ``force=True``).

        All rows carry ``context`` so several contexts can coexist in one
        physical store (Turso Cloud, T11 option B) — every read/delete below is
        scoped ``WHERE context=?`` so a save for one context never touches
        another's rows. Locally each context is a separate file, so the column
        is redundant-but-harmless.

        Three modes (see the save-mode fields on ``Graph``):

        * **incremental delta** (default per-turn path) — atomic upsert of only
          the changed nodes/vectors/links (salience as a relative delta, weight
          promoted monotonically) + targeted deletes. No diff-delete, so it's
          safe under concurrent writers on a shared store.
        * **additive full write** (``_needs_full_write``: fresh graph or a
          context warm-started from the seed) — same atomic upsert but over
          *every* in-memory row, so the store gets rows it's missing. Still no
          diff-delete.
        * **reconcile** (``_needs_diff_delete``: merge only) — absolute upsert
          of all rows + delete this context's store rows no longer in memory.
          The one mode that may delete another writer's rows; never the default.
        """
        if not self._dirty and not force:
            return

        conn = _db.connect(path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            # Keyed by path, not a bare flag — see the field's note. Still once
            # per file per process: _create_store_schema is CREATE ... IF NOT
            # EXISTS throughout, so a repeat is cheap and safe.
            if self._schema_ready != path:
                self._create_store_schema(conn, context)
                self._schema_ready = path

            # P5 — embed-model write guard. Vectors from different embedding models
            # live in different spaces, so on a SHARED store they must never mix. If
            # the store already declares a different model, keep writing the
            # model-agnostic nodes/links but SKIP vectors, and don't overwrite the
            # store's model declaration.
            try:
                _stored_model_row = conn.execute(
                    "SELECT value FROM meta WHERE key='embed_model'").fetchone()
            except Exception as e:  # noqa: BLE001 — narrowed below
                # Self-heal: `_schema_ready` says this path already has the
                # schema, but the file disagrees (observed live: a 0-byte
                # graph_<ctx>.db with an equally-empty -wal, `_schema_ready`
                # still pointing at this exact path from an earlier save that
                # never actually landed on disk — a worker crash/restart or a
                # concurrent writer on the same file mid-creation, same bug
                # class as test_schema_ready_per_path.py, different trigger).
                # Recreating is safe (CREATE ... IF NOT EXISTS throughout);
                # anything else re-raises rather than masking a real failure.
                if "no such table" not in str(e).lower():
                    raise
                self._create_store_schema(conn, context)
                self._schema_ready = path
                _stored_model_row = conn.execute(
                    "SELECT value FROM meta WHERE key='embed_model'").fetchone()
            _stored_model = _stored_model_row[0] if _stored_model_row else None
            write_vectors = (not _stored_model) or (_stored_model == EMBED_MODEL)
            if not write_vectors:
                import sys as _sys
                print(
                    f"neuron: store '{path}' uses embedding model "
                    f"'{_stored_model}', the active one is '{EMBED_MODEL}'. Vectors NOT "
                    f"written (spaces not comparable). Align NS_EMBED_MODEL across "
                    f"all writers, or rebuild the store (scripts/reembed.py).",
                    file=_sys.stderr,
                )

            # P2 — wrap the DATA writes below in a single atomic transaction on the
            # remote tier: commit() flushes them as one all-or-nothing batch, so a
            # concurrent load never observes a half-applied save. Schema/DDL above
            # ran outside it (idempotent, once per process); reads inside still see
            # committed state. On the local tier begin() is not called and the plain
            # commit() behaves exactly as before.
            if _db.REMOTE_TURSO:
                conn.begin()

            # Meta split (T11 P1): SHARED graph-level settings vs PER-USER session
            # state. embed_dim (and embed_model, only when compatible) describe the
            # shared vector space and live in the store meta. The turn counter,
            # last-topic/keywords and session id are one user's
            # working state; on a shared remote store the global meta has no
            # per-user key, so they go to a LOCAL per-user sidecar instead of
            # bleeding across colleagues. On a local single-writer store they stay
            # in meta (unchanged behaviour, keeps legacy files working).
            _shared_meta = [("embed_dim", str(VECTOR_DIM))]
            if write_vectors:
                _shared_meta.append(("embed_model", EMBED_MODEL))
            conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", _shared_meta)

            session_meta = [
                ("session_id",            self.session_id),
                ("turn_count",            str(self.turn_count)),
                ("last_sentiment",        self.last_sentiment),
                ("last_topic",            self.last_topic),
                ("last_keywords",         json.dumps(self.last_keywords)),
                ("last_active_timestamp", str(time.time())),           # E3.3
                ("session_cache",         json.dumps(self._session_cache)),  # L1
            ]
            if _db.REMOTE_TURSO:
                self._save_session_sidecar(path, context, dict(session_meta))
            else:
                conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", session_meta)

            # Flush archived nodes (E1.2/E1.3) — recoverable. The buffer is cleared
            # only after the commit: cleared here, a save failing below lost them.
            # The _graveyard table is created in _create_store_schema, so this is a
            # plain INSERT (no per-save DDL inside the transaction).
            if self._graveyard:
                conn.executemany(
                    "INSERT INTO _graveyard (context, keyword, salience, domain, reason, turn) "
                    "VALUES (?,?,?,?,?,?)",
                    [(context, e["keyword"], int(e.get("salience", 0)), e.get("domain", ""),
                      e.get("reason", ""), int(e.get("turn", 0))) for e in self._graveyard],
                )

            self._save_facts(conn, context)

            # P3 — a reconcile (diff-delete) can drop rows another colleague added
            # to a shared context since we loaded. On a shared remote store, skip
            # the destructive delete unless explicitly allowed (coordinated
            # maintenance): fall back to an additive write so the merge's upserts
            # still land and no one else's rows are lost.
            if self._needs_diff_delete:
                _allow_shared = os.environ.get(
                    "NS_ALLOW_SHARED_RECONCILE", "").strip().lower() in ("1", "true", "yes", "on")
                if _db.REMOTE_TURSO and not _allow_shared:
                    import sys as _sys
                    print(
                        "neuron: reconcile/consolidation on a shared cloud store "
                        "downgraded to additive writes (no deletion of other "
                        "writers' rows). For coordinated maintenance start with "
                        "NS_ALLOW_SHARED_RECONCILE=1.",
                        file=_sys.stderr,
                    )
                    self._save_delta(conn, context, all_rows=True, write_vectors=write_vectors)
                else:
                    self._save_reconcile(conn, context, write_vectors=write_vectors)
            else:
                self._save_delta(conn, context, all_rows=self._needs_full_write,
                                 write_vectors=write_vectors)

            conn.commit()
            self._graveyard = []
            self._reset_tracking()
            # New baseline: our in-memory salience is now what we've persisted our
            # delta against. The store may hold a higher value (concurrent adds);
            # that reconciles on the next load. Deltas are always relative to here.
            self._snapshot_salience()
        except Exception:
            # Discard the transaction so a failed save applies nothing (next turn
            # re-sends the still-dirty state). On every tier: the local engine's
            # connection is cached and its close() does nothing, so a half-written
            # transaction left open was committed by the next save.
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def _save_delta(self, conn, context: str, *, all_rows: bool,
                    write_vectors: bool = True) -> None:
        """Atomic, additive write — no row is ever deleted except the ones this
        graph explicitly removed. Salience is applied as a relative delta and
        link weight is promoted monotonically, so concurrent writers on the same
        node/link don't clobber each other.

        ``all_rows=False`` writes only the tracked dirty delta (per-turn hot
        path). ``all_rows=True`` writes every in-memory row (fresh graph, or a
        context warm-started from the seed) so the store gets rows it's missing —
        still without any diff-delete, so it's safe on a shared store.

        ``write_vectors=False`` skips vector upserts (P5: the store's embedding
        model differs from the active one, so the vectors aren't comparable).
        """
        # Targeted deletes first (a key removed-then-readded in the same cycle was
        # already discarded from the removed set by the mutation helpers).
        if self._removed_nodes:
            conn.executemany("DELETE FROM nodes WHERE context=? AND keyword=?",
                             [(context, k) for k in self._removed_nodes])
            conn.executemany("DELETE FROM node_vectors WHERE context=? AND keyword=?",
                             [(context, k) for k in self._removed_nodes])
            conn.executemany("DELETE FROM refs WHERE context=? AND keyword=?",
                             [(context, k) for k in self._removed_nodes])
        if self._removed_links:
            conn.executemany(
                "DELETE FROM links WHERE context=? AND source=? AND target=? AND link_type=?",
                [(context, s, t, lt) for (s, t, lt) in self._removed_links])

        node_set = self.nodes if all_rows else [nd for nd in self.nodes
                                                if nd.keyword in self._dirty_nodes]
        if node_set:
            rows = []
            for nd in node_set:
                delta = nd.salience - self._salience_baseline.get(nd.keyword, 0)
                t_delta = nd.trust - self._trust_baseline.get(nd.keyword, 0.0)
                rows.append(self._node_row(nd, context) + (delta, t_delta))
            conn.executemany(_NODE_UPSERT_ATOMIC, rows)
            self._write_refs(conn, node_set, context)

        vec_set = self.nodes if all_rows else [nd for nd in self.nodes
                                               if nd.keyword in self._dirty_vectors]
        if vec_set and write_vectors:
            conn.executemany(_VEC_UPSERT, [self._vec_row(nd, context) for nd in vec_set])

        link_set = self.links if all_rows else [lk for lk in self.links
                                                if self._link_key(lk) in self._dirty_links]
        if link_set:
            conn.executemany(_LINK_UPSERT_ATOMIC, [self._link_row(lk, context) for lk in link_set])

    def _save_facts(self, conn, context: str) -> None:
        """Facts are additive in every save mode, so a fact never depends on
        the node it is indexed under: rows are only INSERTed; a merge moves a
        concept row; a supersede flips one status. Nothing else deletes them."""
        if self._moved_concepts:
            conn.executemany("DELETE FROM fact_concepts WHERE context=? AND fact_id=? AND keyword=?",
                             [(context, fid, kw) for fid, kw in self._moved_concepts])
        # A full write (fresh graph, a store that may lack rows) writes every
        # fact, like it does every node: INSERT OR IGNORE makes it idempotent.
        full = self._needs_full_write
        rows = (list(self.facts.values()) if full else
                [self.facts[fid] for fid in self._new_facts if fid in self.facts])
        if full:
            self._new_concepts.update((f["id"], kw) for f in rows for kw in f["concepts"])
        if rows:
            who = (owner_identity(), current_space())
            conn.executemany(_FACT_INSERT, [
                (context, f["id"], f["kind"], f["text"], f["turn"], f["created_at"],
                 f["source"], f["supersedes"], f["status"], f.get("confirmed", 0), f.get("gist", ""), f.get("shown", 0),
                 f.get("situation", ""), f.get("used_reply", 0)) + who
                for f in rows])
        if self._new_concepts:
            conn.executemany(_CONCEPT_INSERT,
                             [(context, fid, kw) for fid, kw in self._new_concepts])
        flinks = self.fact_links if full else self._new_fact_links
        if flinks:
            conn.executemany("INSERT OR IGNORE INTO fact_links (context, src, dst, type) VALUES (?,?,?,?)",
                             [(context, s, d, k) for s, d, k in flinks])
        if self._fact_status:
            conn.executemany("UPDATE facts SET status=? WHERE context=? AND id=?",
                             [(self.facts[fid]["status"], context, fid)
                              for fid in self._fact_status if fid in self.facts])
        if self._fact_conf:
            conn.executemany("UPDATE facts SET confirmed=?, shown=?, gist=?, situation=?, used_reply=? "
                             "WHERE context=? AND id=?",
                             [(self.facts[fid].get("confirmed", 0), self.facts[fid].get("shown", 0),
                               self.facts[fid].get("gist", ""), self.facts[fid].get("situation", ""),
                               self.facts[fid].get("used_reply", 0), context, fid)
                              for fid in self._fact_conf if fid in self.facts])

    def _save_reconcile(self, conn, context: str, *, write_vectors: bool = True) -> None:
        """Structural reconcile (merge only): absolute upsert of every in-memory
        row, then delete this context's store rows no longer present in memory
        (delete-by-diff, scoped to this context). This is the one save that may
        delete another writer's rows, so it's reserved for deliberate structural
        edits, never the per-turn path. ``write_vectors=False`` skips vector
        upserts when the store's embedding model differs from the active one (P5)."""
        if self.nodes:
            conn.executemany(_NODE_UPSERT, [self._node_row(nd, context) for nd in self.nodes])
            self._write_refs(conn, self.nodes, context)
            if write_vectors:
                conn.executemany(_VEC_UPSERT, [self._vec_row(nd, context) for nd in self.nodes])
        if self.links:
            conn.executemany(_LINK_UPSERT, [self._link_row(lk, context) for lk in self.links])
        mem_kw      = {nd.keyword for nd in self.nodes}
        existing_kw = {row[0] for row in
                       conn.execute("SELECT keyword FROM nodes WHERE context=?", (context,))}
        stale_nodes = existing_kw - mem_kw
        if stale_nodes:
            conn.executemany("DELETE FROM nodes WHERE context=? AND keyword=?",
                             [(context, k) for k in stale_nodes])
            conn.executemany("DELETE FROM node_vectors WHERE context=? AND keyword=?",
                             [(context, k) for k in stale_nodes])

        mem_lk      = {self._link_key(lk) for lk in self.links}
        existing_lk = {(r[0], r[1], r[2]) for r in
                       conn.execute("SELECT source, target, link_type FROM links WHERE context=?",
                                    (context,))}
        stale_links = existing_lk - mem_lk
        if stale_links:
            conn.executemany(
                "DELETE FROM links WHERE context=? AND source=? AND target=? AND link_type=?",
                [(context, s, t, lt) for (s, t, lt) in stale_links])

    def load_sqlite(self, path: str, *, context: str = "default") -> None:
        if not _db.REMOTE_TURSO and not os.path.exists(path):
            return
        conn = _db.connect(path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            # T64: a PRISTINE store can exist without a schema — pyturso creates
            # an empty 0-byte file on connect (see db._ensure_parent_dir notes),
            # and a fresh shared cloud DB has no tables until the first save.
            # Reading meta then raises "no such table: meta" and crashed the
            # whole load (hence store_turn). Treat it as "empty store": load
            # nothing; the first save creates the schema, exactly like the
            # missing-file path above.
            try:
                meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            except Exception as e:
                log.debug("no meta table; treating store as empty: %s", e)
                return

            def _as_float(v):
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return None

            # Session/working state (T11 P1): on a shared remote store read it
            # from THIS user's local sidecar, not the shared global meta; on a
            # local store it's just the store's meta (single writer). embed_model /
            # embed_dim below always come from the store (shared, must be consistent).
            smeta = self._load_session_sidecar(path, context) if _db.REMOTE_TURSO else meta
            self.session_id    = smeta.get("session_id", "")
            try:
                self.turn_count = int(smeta.get("turn_count", "0") or 0)
            except (TypeError, ValueError):
                self.turn_count = 0
            self.last_sentiment = smeta.get("last_sentiment", "neutral")
            self.last_topic    = smeta.get("last_topic", "")
            try:
                self.last_keywords = json.loads(smeta.get("last_keywords", "[]"))
            except (json.JSONDecodeError, TypeError):
                self.last_keywords = []
            # Sleep-mode / pre-staging state (E3.3/E3.4)
            self._loaded_ts      = _as_float(smeta.get("last_active_timestamp"))
            # L1: Session cache (working memory)
            try:
                self._session_cache = json.loads(smeta.get("session_cache", "{}"))
            except (json.JSONDecodeError, TypeError):
                self._session_cache = {}

            # Guard modello<->store: i vettori salvati con un modello diverso vivono
            # in uno spazio diverso e NON sono confrontabili col modello attivo. Se
            # non combaciano, ignora i vettori salvati (verranno ricalcolati col
            # modello attivo) e avvisa di rigenerare lo store con scripts/reembed.py.
            _stored_model = meta.get("embed_model")
            _stored_dim   = meta.get("embed_dim")
            _vec_incompatible = bool(
                (_stored_model and _stored_model != EMBED_MODEL)
                or (_stored_dim and _stored_dim != str(VECTOR_DIM))
            )
            if _vec_incompatible:
                import sys as _sys
                print(
                    f"neuron: store '{path}' holds vectors from model "
                    f"'{_stored_model}' (dim {_stored_dim}) but the active model is "
                    f"'{EMBED_MODEL}' (dim {VECTOR_DIM}). Stored vectors are IGNORED "
                    f"and recomputed with the active model. Regenerate them with: "
                    f"python scripts/reembed.py",
                    file=_sys.stderr,
                )

            cols     = [c[1] for c in conn.execute("PRAGMA table_info(nodes)").fetchall()]
            has_extra   = "entities" in cols
            # Scope by context only when the store has the column — the seed DB
            # and legacy pre-context files don't, and must load unfiltered.
            has_context = "context" in cols
            has_trust   = "trust" in cols
            base_sql  = ("SELECT keyword, turn, topic, domain, sentiment, salience, "
                         "entities, tags, refs" + (", trust" if has_trust else "")
                         + " FROM nodes")
            conds: list[str] = []
            params: list = []
            if has_context:
                conds.append("context=?"); params.append(context)
            where = (" WHERE " + " AND ".join(conds)) if conds else ""
            rows = conn.execute(f"{base_sql}{where} ORDER BY id", params).fetchall()

            self.nodes.clear()
            for row in rows:
                nd = Node(keyword=row[0], turn=row[1], topic=row[2],
                          domain=row[3], sentiment=row[4], salience=row[5])
                if has_extra and row[6]:
                    nd.entities   = json.loads(row[6]) if isinstance(row[6], str) else row[6]
                    nd.tags       = json.loads(row[7]) if isinstance(row[7], str) else row[7]
                    nd.references = json.loads(row[8]) if isinstance(row[8], str) else row[8]
                if has_trust:
                    nd.trust = float(row[9] or 0.0)
                self.nodes.append(nd)

            # G2 — union del blob legacy con la tabella refs (dedup su chiave
            # naturale, cap 20 come merge_refs). Tabella assente = store legacy.
            try:
                rq = "SELECT keyword, path, project_id, by FROM refs"
                rrows = (conn.execute(rq + " WHERE context=?", (context,))
                         if has_context else conn.execute(rq)).fetchall()
            except Exception:
                rrows = []
            if rrows:
                by_kw: dict = {}
                for kw, rpath, pid, by in rrows:
                    by_kw.setdefault(kw, []).append(
                        {"path": rpath, "project_id": pid, "by": by})
                for nd in self.nodes:
                    extra = by_kw.get(nd.keyword)
                    if not extra:
                        continue
                    seen = {(r.get("path"), r.get("project_id"), r.get("by"))
                            for r in (nd.references or [])}
                    merged = list(nd.references or [])
                    merged += [r for r in extra
                               if (r["path"], r["project_id"], r["by"]) not in seen]
                    nd.references = merged[:MAX_REFERENCES]

            # Load vectors (scoped by context when available)
            vec_map: dict[str, list[float]] = {}
            try:
                if _vec_incompatible:
                    vrows = []
                elif has_context:
                    vrows = conn.execute("SELECT keyword, embedding FROM node_vectors "
                                         "WHERE context=?", (context,))
                else:
                    vrows = conn.execute("SELECT keyword, embedding FROM node_vectors")
                for row in vrows:
                    vec_map[row[0]] = unpack_vector(row[1])
            except Exception as e:
                log.warning("vector load failed (falling back to per-keyword embed): %s", e)
            for nd in self.nodes:
                nd.vector = vec_map.get(nd.keyword) or _get_vector(nd.keyword)
            self._rebuild_node_map()

            # Load links (scoped by context when available)
            self.links.clear()
            # co_activation_count is absent in legacy/seed stores → select it only
            # when present, else default to 0 (E2.1).
            link_cols = [c[1] for c in conn.execute("PRAGMA table_info(links)").fetchall()]
            coact_sql = "co_activation_count" if "co_activation_count" in link_cols else "0"
            tctx_sql  = "target_context" if "target_context" in link_cols else "NULL"
            select = ("SELECT source, target, link_type, weight, rationale, "
                      f"created_turn, last_active_turn, inactive_turns, {coact_sql}, "
                      f"{tctx_sql} FROM links")
            if has_context:
                link_rows = conn.execute(select + " WHERE context=? ORDER BY id", (context,))
            else:
                link_rows = conn.execute(select + " ORDER BY id")
            for row in link_rows:
                _last_active = row[6] or 0
                # A1 (Piano 05): the persisted inactive_turns can be stale by
                # design (inactive links are no longer re-upserted every turn).
                # Derive it from the invariant turn_count - last_active_turn,
                # clamped >= stored value for safety (shared stores mix writers
                # with different per-user turn_counts; legacy rows may have
                # last_active_turn=0).
                _derived = max(0, self.turn_count - _last_active) if _last_active > 0 \
                    else (row[7] or 0)
                link = Link(
                    source=row[0], target=row[1], link_type=row[2], weight=row[3],
                    rationale=row[4] or "",
                    created_turn=row[5] or 0,
                    last_active_turn=_last_active,
                    inactive_turns=max(_derived, row[7] or 0) if _last_active > 0 else _derived,
                    co_activation_count=row[8] or 0,
                    target_context=row[9],
                )
                self.links.append(link)

            # Facts (ADR-015), then the legacy `episodes` rows that are not facts
            # yet: a store written before 6.10 — or still written by an older
            # client on a shared store — is migrated on load, saved at the next
            # save. The `episodes` table itself is never written again.
            self.facts.clear()
            try:
                # `confirmed` (ADR-015 D8) is absent from a store not yet saved
                # by this version: read it as 0 there, the next save adds it.
                cols = "id, kind, text, turn, created_at, source, supersedes, status"
                have = self._table_cols(conn, "facts")
                # The same for `gist`: absent from a store not yet saved by 6.11.
                extra = [c for c in ("confirmed", "gist", "shown", "situation", "used_reply") if c in have]
                for row in conn.execute(
                        f"SELECT {', '.join([cols, *extra])} FROM facts WHERE context=?", (context,)):
                    fid, kind, text, turn, created, source, sup, status = row[:8]
                    more = dict(zip(extra, row[8:]))
                    self.facts[fid] = {"id": fid, "kind": kind, "text": text, "turn": turn or 0,
                                       "created_at": created, "source": source,
                                       "supersedes": sup, "status": status, "concepts": [],
                                       "confirmed": more.get("confirmed") or 0,
                                       "gist": more.get("gist") or "",
                                       "shown": more.get("shown") or 0,
                                       "situation": more.get("situation") or "",
                                       "used_reply": more.get("used_reply") or 0}
                for fid, kw in conn.execute(
                        "SELECT fact_id, keyword FROM fact_concepts WHERE context=?", (context,)):
                    if fid in self.facts:
                        self.facts[fid]["concepts"].append(kw)
            except Exception as e:
                log.debug("fact load skipped (table may be absent): %s", e)
            try:   # absent from a store not yet saved by this version
                self.fact_links = {(s, d, k) for s, d, k in conn.execute(
                    "SELECT src, dst, type FROM fact_links WHERE context=?", (context,))}
            except Exception as e:
                log.debug("fact link load skipped (table may be absent): %s", e)
            legacy: list = []
            try:
                if has_context:
                    erows = conn.execute(
                        "SELECT keyword, turn, text FROM episodes WHERE context=? "
                        "ORDER BY turn, keyword", (context,))
                else:
                    erows = conn.execute(
                        "SELECT keyword, turn, text FROM episodes ORDER BY turn, keyword")
                legacy = list(erows)
            except Exception as e:
                log.debug("episode load skipped (table may be absent): %s", e)
        finally:
            conn.close()
        self._rebuild_node_map()
        self._reset_tracking()
        self._rebuild_fact_index()
        self.import_episodes(legacy)
        # The loaded rows already live in the store, so the next save only needs
        # the dirty delta (incremental, atomic — safe under concurrent writers).
        self._needs_full_write = False
        self._snapshot_salience()   # baseline for atomic relative-salience saves
