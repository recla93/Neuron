"""Embedding + hybrid vector search (T57, ADR-006 — logic moved out of server.py).

IMPORTANT — state stays in server, logic lives here. The test-suite (and the
runtime toggles) monkeypatch attributes ON THE SERVER MODULE: ``_srv._embedder``,
``_srv._embed_cache``, ``_srv.TURSO_ENGINE``, ``_srv._sqlite_usable``,
``_srv._active_db_path``, ``_srv._db.connect_local`` ...
To keep every one of those patches working with ZERO test migration, the
functions below resolve all mutable/patchable state through the server module
namespace AT CALL TIME (``_S()``, a lazy import — no circular import: server
imports this module at load, this module imports server only inside calls).

A later ADR-006 step may invert this dependency (state object injected, tests
patching ``neuron.search``), but that requires migrating the tests in the same
commit. Until then this file only owns LOGIC, byte-equivalent to the original.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import math
import os
import re
import threading
import weakref
from array import array

from neuron.extraction import DOMAIN_ALIASES, STOP_WORDS, _fold_accents

log = logging.getLogger("neuron.search")
from neuron.db import SQLITE_MIN_VALID_SIZE
from neuron.models import pack_vector, unpack_vector, sim as _sim, gap as _gap, unsim as _unsim


def _S():
    """The server module = the shared state/config namespace (see module docstring)."""
    from neuron import server as _srv
    return _srv


# ---------------------------------------------------------------------------
# Embedder (state: _embedder / _embed_dim_checked / _embed_cache on server)
# ---------------------------------------------------------------------------


def register_custom(text_embedding, name: str) -> None:
    """Make a model of models.CUSTOM_ONNX loadable by name (once per process)."""
    from neuron.models import CUSTOM_ONNX, VECTOR_DIM, _KNOWN_DIMS
    if name not in CUSTOM_ONNX or not hasattr(text_embedding, "add_custom_model"):
        return
    from fastembed.common.model_description import ModelSource, PoolingType
    if any(m.get("model") == name for m in text_embedding.list_supported_models()):
        return
    file, pooling = CUSTOM_ONNX[name]
    text_embedding.add_custom_model(model=name, pooling=getattr(PoolingType, pooling), normalization=True,
                                    sources=ModelSource(hf=name), model_file=file,
                                    dim=_KNOWN_DIMS.get(name.rsplit("/", 1)[-1], VECTOR_DIM))


def _get_embedder():
    """Lazy-load the embedding model on first use (avoids slow startup)."""
    s = _S()
    if s._embedder is None:
        register_custom(s.TextEmbedding, s.NS_EMBED_MODEL)
        # ponytail: see neurag/embedder.py for the measured rationale (~4%
        # lower resident memory, no latency cost) — keep the two in sync.
        s._embedder = s.TextEmbedding(s.NS_EMBED_MODEL, threads=2, enable_cpu_mem_arena=False)
    return s._embedder


def _embed_one(text: str) -> list[float]:
    """Uncached single embed + one-shot dimension guard.

    The guard runs ONCE per process (flag set on first call) — it's a startup
    sanity check that the configured model matches VECTOR_DIM, not a per-call
    gate. Keeping it one-shot is load-bearing: the test suite shares a global
    embedder across cases, and a re-arming guard would make a mismatch in one
    test cascade into every later one."""
    s = _S()
    # fastembed yields numpy arrays; coerce to a plain list of floats so that
    # downstream truthiness checks (``if not v``), JSON export and struct
    # packing never see an ndarray ("truth value of an array is ambiguous").
    vec = [float(x) for x in list(_get_embedder().embed([text]))[0]]
    # Vettori unitari: dedup semantica, stimulus e auto-link confrontano con il
    # prodotto scalare e soglie in [-1, 1]. paraphrase-multilingual-MiniLM-L12-v2
    # (default da ADR-001) esce NON normalizzato (norma ~3-4), quindi ogni
    # coppia di keyword multi-parola superava 0.90 e veniva fusa nel primo nodo.
    # vector_distance_cos() e _cos() sono invarianti alla scala: nessun effetto lì.
    norm = sum(x * x for x in vec) ** 0.5
    if norm > 0:
        vec = [x / norm for x in vec]
    if not s._embed_dim_checked:
        s._embed_dim_checked = True
        if len(vec) != s.VECTOR_DIM:
            raise RuntimeError(
                f"Embedding model '{s.NS_EMBED_MODEL}' produces {len(vec)}-dim vectors "
                f"but VECTOR_DIM={s.VECTOR_DIM}. Set NS_EMBED_DIM={len(vec)} and re-embed "
                f"the store (scripts/reembed.py), or choose a {s.VECTOR_DIM}-dim model."
            )
    return vec


def _get_embedding(text: str) -> list[float]:
    """Semantic embedding via fastembed (model = NS_EMBED_MODEL, dim = VECTOR_DIM),
    memoized per (embedder, text). See ``_embed_one`` for the dimension guard."""
    s = _S()
    key = (id(_get_embedder()), text)
    cached = s._embed_cache.get(key)
    if cached is not None:
        return cached
    vec = _embed_one(text)
    if len(s._embed_cache) >= s._EMBED_CACHE_MAX:
        # Evict a batch of the oldest keys at once (dict preserves insertion order)
        # so we amortize eviction instead of paying it on every insert past the cap.
        for stale in list(s._embed_cache)[: max(1, s._EMBED_CACHE_MAX // 10)]:
            s._embed_cache.pop(stale, None)
    s._embed_cache[key] = vec
    return vec


# ---------------------------------------------------------------------------
# File checks
# ---------------------------------------------------------------------------


def _sqlite_usable(path: "str | None") -> bool:
    """True only if `path` is a real SQLite/Turso DB: not missing, not a stub.

    A valid SQLite file is >= 512 bytes and starts with the magic header. Used on
    the other contexts' graph files (cross_context_matches). It was named
    `_seed_usable` while the seed DB (base_knowledge.db) shipped; gone in 6.9.0."""
    try:
        if not path or not os.path.isfile(path) or os.path.getsize(path) < SQLITE_MIN_VALID_SIZE:
            return False
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Hybrid vector search: Turso SQL (vector_distance_cos) or Python fallback
# ---------------------------------------------------------------------------


def _permanent_vector_failure(exc: Exception, path: str | None = None) -> bool:
    """True if `exc` says the engine has NO vector_distance_cos at all.

    That's permanent for this process (plain sqlite3, or a pyturso build without
    it), so the SQL tier is latched off: retrying it every call costs the failed
    query *plus* the reconnect that follows it. Transient errors (locks, corrupt handle) are NOT latched — they
    keep the existing drop-and-retry behaviour.

    `path` tells the two cases apart, which the error alone does not. A FILE
    that fell back to sqlite3 under the L2 downgrade (another process held the
    lock) raises the same `no such function` as an engine without vectors, but
    says nothing about the engine: pyturso is fine, that handle lacks the
    function. Latching the global there switched the native SQL tier off on
    healthy graphs too — and with it `cross_context_matches`, i.e. context
    routing. With a known path the skip stays file-scoped: return True (skip
    THIS file) without touching `_vector_sql_ok`.
    """
    if "no such function" not in str(exc).lower():
        return False
    s = _S()
    if path is not None and path in s._db.DEGRADED_PATHS:
        return True
    if s._vector_sql_ok:
        s._vector_sql_ok = False
        log.warning(
            "Engine has no vector_distance_cos (%s) — vector search falls back "
            "to the Python cosine loop for this process.", exc,
        )
    return True


HUB_MIN_EXCESS = _gap(0.05)   # below this the excess is measurement noise, not a hub


def hub_excess(g) -> dict[str, float]:
    """Per node, how much closer it sits to the whole graph than a normal node.

    Measured 2026-09-14 on 368 nodes: a dozen short rare tokens (`vram`,
    `lombok`, `gui`, `puntatore-contesto`) average 0.36-0.42 cosine to every
    other node against a graph mean of 0.24, so they fell in the 0.30-0.75
    band for 60-83% of all possible queries — in nearly every ranking, whatever
    the topic. That is the embedder, not the memory: it parks unknown tech
    words together. Centering by each node's excess (its mean to all others,
    minus the graph's mean of those) leaves a normal node untouched and costs
    a hub exactly what it is. Only the penalty side is ever applied (see
    hub_penalty): a node far from everything is far from this query too.

    Cached on the graph, keyed by how many nodes carry a vector: a new node
    recomputes it, a re-embedded one does not (rare, and the drift is small).
    Numpy is a fastembed dependency; without it there is no correction, not a
    crash.
    """
    nodes = [nd for nd in g.nodes if nd.vector is not None and len(nd.vector)]
    key = (len(nodes), len(g.nodes))
    cached = getattr(g, "_hub_cache", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    excess: dict[str, float] = {}
    if len(nodes) >= 3:
        try:
            import numpy as np
        except ImportError:
            np = None
        if np is not None:
            # ponytail: all pairs on every recompute, ~10 ms at 400 nodes;
            # sample the columns if a graph ever grows past a few thousand.
            m = np.asarray([nd.vector for nd in nodes], dtype=np.float32)
            m /= (np.linalg.norm(m, axis=1, keepdims=True) + 1e-9)
            sims = m @ m.T
            np.fill_diagonal(sims, 0.0)
            mean = sims.sum(axis=1) / (len(nodes) - 1)
            ex = mean - mean.mean()
            excess = {nd.keyword: float(e) for nd, e in zip(nodes, ex)}
    g._hub_cache = (key, excess)
    return excess


def hub_penalty(excess: dict[str, float], keyword: str) -> float:
    """What a keyword's similarity loses for being a hub: its excess, if it is one."""
    e = excess.get(keyword, 0.0)
    return e if e >= HUB_MIN_EXCESS else 0.0


def _search_embeddings(
    query_keywords: list[str],
    top_n: int = 8,
    graph=None,
) -> list[tuple[str, float]]:
    import os
    s = _S()
    g = graph or s._g.get()
    _cache_key = (id(g), tuple(sorted(query_keywords)), top_n)
    _cached = s._turn_search_cache.get(_cache_key)
    if _cached is not None and _cached[0]() is g:
        return _cached[1]
    query_vec = s._get_embedding(" ".join(query_keywords))
    query_blob = pack_vector(query_vec)

    SIM_THRESHOLD = _sim(0.3)
    # Hub centering (hub_excess): applied on BOTH tiers, after the raw cosine.
    # Only hubs can lose rank, so fetching top_n + (number of hubs) from SQL
    # keeps the adjusted top_n exact.
    excess = hub_excess(g)
    n_hubs = sum(1 for e in excess.values() if e >= HUB_MIN_EXCESS)

    if s.TURSO_ENGINE and s._vector_sql_ok:
        # Only the active graph. The seed DB was merged in here too, and it is
        # Neuron's own manual: `store_turn`, `dedup`, `consolidate` came back
        # for every query in every context, even ones that never held them.
        # On the Turso Cloud tier saves go to the shared store: a local
        # graph_<ctx>.db is a FROZEN SNAPSHOT whose outdated vectors would
        # outrank current cloud ones (ghost concepts) — so no file there.
        adp = s._active_db_path()
        merged: dict[str, float] = {}
        if adp and os.path.exists(adp) and not getattr(s._db, "REMOTE_TURSO", False):
            try:
                conn = s._db.connect_local(adp)
                rows = conn.execute(
                    "SELECT keyword, sim FROM ("
                    "  SELECT keyword, 1.0 - vector_distance_cos(embedding, ?) AS sim "
                    "  FROM node_vectors"
                    ") WHERE sim > ? ORDER BY sim DESC LIMIT ?",
                    (query_blob, SIM_THRESHOLD, top_n + n_hubs),
                ).fetchall()
                conn.close()
                merged = {kw: round(sim, 4) for kw, sim in rows}
            except Exception as e:
                # Any DB/engine error must fall through to the Python path.
                if not _permanent_vector_failure(e, adp):
                    log.debug("Turso vector search failed (using Python fallback): %s", e)
        if merged:
            adjusted = [(kw, round(v - hub_penalty(excess, kw), 4)) for kw, v in merged.items()]
            result = sorted(((kw, v) for kw, v in adjusted if v > SIM_THRESHOLD),
                            key=lambda kv: -kv[1])[:top_n]
            s._turn_search_cache[_cache_key] = (weakref.ref(g), result)
            return result

    # --- Python fallback (non-Turso, or every Turso query failed) ---
    # TRUE cosine; a missing vector is embedded ONCE and cached on the node.
    # Complexity ceiling (P1 #7): this is an O(N) linear scan over all nodes per
    # query — fine up to ~1000 nodes (MAX_NODES, default 1000). The Turso path
    # above is a full scan too: no vector index is created (no vector_top_k).
    import numpy as np   # the Python dot below cost 4.6M multiplications per 5 pre_turns (02/12)
    qv = np.asarray(query_vec, dtype=np.float64)
    q_norm = float(np.sqrt(qv @ qv)) or 1.0
    scores: list[tuple[str, float]] = []
    for nd in g.nodes:
        # A vector of another width is another model's: stale, embedded again.
        # Until 2026-12-11 it was truncated, a cosine over half a vector.
        if nd.vector is None or len(nd.vector) != len(qv):
            nd.vector = s._get_embedding(nd.keyword)
            g.mark_vector_dirty(nd.keyword)
        v = nd.vector
        # length check, not truthiness — numpy arrays raise on `not v`
        if v is None or len(v) != len(qv):
            continue
        vv = np.asarray(v, dtype=np.float64)
        dot = float(qv @ vv)
        denom = q_norm * (float(np.sqrt(vv @ vv)) or 1.0)
        sim = dot / denom - hub_penalty(excess, nd.keyword)
        # Same floor as the Turso tier (T78): the fallback used `sim > 0`, so
        # it returned weak matches the SQL tier would filter out — the two
        # tiers disagreed on what "related" means and could fill top_n with
        # noise. One threshold, both tiers.
        if sim > SIM_THRESHOLD:
            scores.append((nd.keyword, round(sim, 4)))
    scores.sort(key=lambda x: -x[1])
    result = scores[:top_n]
    s._turn_search_cache[_cache_key] = (weakref.ref(g), result)
    return result


def _recall_texts(g, nd) -> list[str]:
    """What a node KNOWS, one text per fact: `name. topic`, then `name. fact`
    for each fact. Not all in one text: the model reads 128 tokens and cuts
    the rest, so a node with five facts was judged on the first one or two."""
    return ([f"{nd.keyword}. {nd.topic or ''}"]
            + [f"{nd.keyword}. {e['text']}" for e in g.episodes.get(nd.keyword, [])])


# (_emb_id(embedder), text) -> unit vector. Its own cache, not `_embed_cache`: one
# vector per fact is ~6000 texts at MAX_NODES=1000, past that cache's 4096 cap,
# and an evicted text would be embedded again on every query.
_RECALL_VECS: dict = {}
_RECALL_NP: dict = {}     # (eid, text) -> (the _RECALL_VECS list, it as a numpy array)
# The embedder id the caches are keyed by: a serial per embedder object, not
# id(), which Python reuses once an object dies. A test's fake embedder at a
# freed address got the vectors of the model that lived there (02/12: cached
# vs fresh cosine 0.018, the fact scored 0.22 and was never shown).
_EMB_IDS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_EMB_NEXT = [0]


def _emb_id(emb) -> int:
    try:
        eid = _EMB_IDS.get(emb)
        if eid is None:
            _EMB_NEXT[0] += 1
            eid = _EMB_IDS[emb] = _EMB_NEXT[0]
        return eid
    except TypeError:    # not weak-referenceable: fall back to its address
        return id(emb)


def _as_np(key, raw):
    """`raw` (a _RECALL_VECS list) as a float64 array, converted once per text:
    converting every call cost 83 ms for 2,500 texts, a stack of ready arrays
    7 ms (02/12). Valid only for the very list _RECALL_VECS holds now (`is`),
    which can be rebuilt. float64 like the Python sum it replaces."""
    import numpy as np
    hit = _RECALL_NP.get(key)
    if hit is None or hit[0] is not raw:
        hit = _RECALL_NP[key] = (raw, np.asarray(raw, dtype=np.float64))
    return hit[1]
# The recall texts of every graph this process has used, by graph id. The cache
# and its file keep their union: a recall reads the project's graph AND the user
# graph (2026-11-26), and keeping only the last graph's texts evicted the other
# on every message, so the project's facts were skipped while they re-embedded.
_RECALL_LIVE: dict = {}
# Embedding the whole `ai` graph took 47 s (713 texts, 2026-11-04): paid once,
# then kept in a file next to the graphs — a cache, rebuilt if it is lost.
# More missing texts than this are embedded in the background, so the first
# query after an install answers with what is there instead of blocking.
_RECALL_FILE = "_recall_vectors.bin"
# A recall text of up to 128 tokens costs ~120 ms on a 4-core laptop CPU
# (measured 2026-11-08: 137 texts in 16.6 s; short sentences ~8 ms). 64 inline
# texts blocked a recall for ~8 s, past the hook's 2.5 s timeout.
_RECALL_INLINE_MAX = 8
_RECALL_BATCH = 16      # vectors land batch by batch, so the facts embedded first are usable early
_recall_disk: "dict | None" = None          # sha1(text) -> vector, read once
_recall_warming = False


def _persistable(emb) -> bool:
    """Only the real model's vectors go to disk, never a test's fake embedder."""
    return type(emb).__module__.startswith("fastembed")


def _recall_path() -> "str | None":
    d = getattr(getattr(_S(), "_g", None), "_graphs_dir", None)
    return os.path.join(d, _RECALL_FILE) if d else None


def _recall_from_disk() -> dict:
    global _recall_disk
    if _recall_disk is None:
        _recall_disk = {}
        path = _recall_path()
        try:
            with open(path, "rb") as f:
                head = json.loads(f.readline())
                if head.get("model") == _S().NS_EMBED_MODEL:
                    dim = int(head["dim"])
                    while len(h := f.read(20)) == 20:
                        vec = array("f")
                        vec.frombytes(f.read(4 * dim))
                        _recall_disk[h] = list(vec)
        except (OSError, TypeError, ValueError, KeyError):
            pass
    return _recall_disk


def _recall_to_disk(eid: int, texts: "set[str]") -> None:
    path = _recall_path()
    rows = [(t, _RECALL_VECS[(eid, t)]) for t in texts if (eid, t) in _RECALL_VECS]
    if not path or not rows:
        return
    try:
        # One .tmp per writer: the recall-warm thread and an inline save could
        # write the same file at once (review 11/12); os.replace keeps the last.
        tmp = f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"
        import glob
        import time   # a writer killed mid-write leaves its .tmp: one older than an hour goes now
        for old in glob.glob(glob.escape(path) + ".*.tmp"):
            try:
                if old != tmp and time.time() - os.path.getmtime(old) > 3600:
                    os.remove(old)
            except OSError:
                pass   # another process holds it, or it just went
        with open(tmp, "wb") as f:
            f.write((json.dumps({"model": _S().NS_EMBED_MODEL, "dim": len(rows[0][1])}) + "\n").encode())
            for t, v in rows:
                f.write(hashlib.sha1(t.encode()).digest() + array("f", v).tobytes())
        os.replace(tmp, path)
    except OSError as e:
        log.debug("recall vectors not saved: %s", e)
        try:      # a named .tmp left behind would never be overwritten again
            os.remove(tmp)
        except OSError:
            pass


def _embed_recall(emb, eid: int, texts: list[str]) -> None:
    for t, v in zip(texts, emb.embed(texts, batch_size=_RECALL_BATCH)):
        v = [float(x) for x in v]
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        _RECALL_VECS[(eid, t)] = [x / norm for x in v]


def _fact_text(f: dict) -> str:
    """What a fact is embedded as: its concepts, then its sentence."""
    return ", ".join(f["concepts"]) + ". " + f["text"]


# The user's past messages as vectors only (never text), for the deja vu gate: one
# float16 file per embedding size in the graphs folder, the newest MSG_STORE_CAP kept.
MSG_STORE_CAP = 5000
MSG_STORE_MIN = 100        # below this the raw floor decides: the crowding needs neighbours
_MSG_CACHE: dict = {}      # path -> (file size, float32 array)


def _msg_path(folder: str, dim: int) -> str:
    """One file per model: MiniLM and granite are both 384-dim, and their spaces
    must not mix (2026-12-08). mpnet keeps the name it had: the name is fixed per
    model, not tied to the default, which moved to granite on 2026-12-11."""
    model = _S().NS_EMBED_MODEL
    tail = "" if model.endswith("/paraphrase-multilingual-mpnet-base-v2") else "_" + re.sub(r"[^\w.-]", "_", model.rsplit("/", 1)[-1])
    return os.path.join(folder, f"msgvecs_{dim}{tail}.f16")


def _msg_store(folder: str, dim: int):
    import numpy as np
    path = _msg_path(folder, dim)
    size = os.path.getsize(path) if os.path.exists(path) else 0
    hit = _MSG_CACHE.get(path)
    if hit is None or hit[0] != size:            # another worker appended: reload
        raw = open(path, "rb").read() if size else b""
        raw = raw[:len(raw) - len(raw) % (2 * dim)]   # a torn last record is dropped
        hit = (size, np.frombuffer(raw, dtype=np.float16).reshape(-1, dim).astype(np.float32))
        _MSG_CACHE[path] = hit
    return path, hit[1]


def _msg_record(folder: str, q) -> None:
    import numpy as np
    path, arr = _msg_store(folder, len(q))
    v = np.asarray(q, dtype=np.float16)
    # ponytail: two workers may append at once; a torn tail is cut before the next
    # append, and the cap rewrite can lose one concurrent append. A lock file if it matters.
    if len(arr) >= MSG_STORE_CAP * 1.2:
        keep = np.vstack([arr[-MSG_STORE_CAP:].astype(np.float16), v[None]])
        open(path, "wb").write(keep.tobytes())
        _MSG_CACHE[path] = (os.path.getsize(path), keep.astype(np.float32))
    else:
        with open(path, "ab") as fh:
            # A record torn by a killed worker would shift every later one: cut
            # the file back to whole records before appending (review, 07/12).
            size = fh.seek(0, os.SEEK_END)
            if size % (2 * len(q)):
                fh.truncate(size - size % (2 * len(q)))
                fh.seek(0, os.SEEK_END)
            fh.write(v.tobytes())
        _MSG_CACHE[path] = (os.path.getsize(path), np.vstack([arr, v[None].astype(np.float32)]))


def _crowd(vecs, v, k: int = 20, skip_self: bool = False) -> float:
    """Mean cosine of ``v`` to its ``k`` nearest rows of ``vecs``."""
    import numpy as np
    s = np.sort(vecs @ v)
    if skip_self:
        s = s[:-1]
    return float(s[-k:].mean()) if len(s) else 0.0


def deja_vu(query: str, graphs, floor: float, exclude: "set | None" = None, embed=None,
            msg_dir: str = "", tau: float = -0.056, dens_w: float = 0.25):
    """The active fact whose SITUATION is closest to ``query``, as (fact, cosine),
    or None. Its own channel, not a term of the fact score: the situation appended
    to the fact text was at par on 200 judged messages, the message matched against
    the situation alone gave 0.54 precision at 0.55 and 25 useful facts the fact
    recall missed (work/worker/dejavu.py, 2026-12-07).
    The best is taken over ALL active facts, then dropped if ``exclude`` holds it:
    excluding first let a weak runner-up fire once the right fact was already
    shown (live, 2026-12-07), and the offline measure never fired runner-ups.
    Gate: with ``msg_dir`` and at least MSG_STORE_MIN past messages there, the
    best fires if cos - crowd(its 20 nearest past messages) - dens_w * crowd(its
    20 nearest other situations) >= tau; a generic situation sits near many
    messages and pays for it. 44 judged picks on 231 held-out turns: 24 useful of
    35 against 15 of 22 for the raw floor, same precision (deja2.py). Otherwise
    the raw ``floor``. The message is recorded after it is scored."""
    import numpy as np
    exclude = exclude or set()
    pairs = []
    for g in graphs:
        cands = [f for f in getattr(g, "facts", {}).values()
                 if f["status"] == "active" and f.get("situation")]
        if not cands:
            continue
        if embed:      # a caller's own embedding (tests): never mixed with the model's cache
            pairs += [(f, np.asarray(embed(f["situation"]), dtype=np.float64)) for f in cands]
        else:          # arrays converted once per text (_as_np): converting each call doubled pre_turn
            eid = _ensure_recall_vecs(g)
            pairs += [(f, _as_np((eid, f["situation"]), v)) for f in cands
                      if (v := _RECALL_VECS.get((eid, f["situation"]))) is not None]
    if not pairs:
        return None
    q = np.asarray((embed or _get_embedding)(query), dtype=np.float64)
    V = np.stack([v for _f, v in pairs])
    sims = V @ q
    k = int(sims.argmax())
    best = (pairs[k][0], float(sims[k]))
    past = None
    if msg_dir:
        try:
            _path, past = _msg_store(msg_dir, len(q))
            _msg_record(msg_dir, q)
        except OSError as e:
            log.warning("message store skipped: %s", e)
    if past is not None and len(past) >= MSG_STORE_MIN:
        v = V[k].astype(np.float32)
        # Read on mpnet's scale, where tau and dens_w were tuned: the density term
        # is a position, so no carried constant fits a compressed scale (granite
        # fired 0 of 189 that way; on mpnet's scale 21, precision 0.82, 08/12).
        fire = (_unsim(best[1]) - _unsim(_crowd(past, v))
                - dens_w * _unsim(_crowd(V.astype(np.float32), v, skip_self=True))) >= tau
    else:
        fire = best[1] >= floor
    return None if not fire or best[0]["id"] in exclude else best


def _ensure_recall_vecs(graph, per: "dict | None" = None) -> int:
    """Make sure every recall text of ``graph`` has a vector: the nodes' texts
    (_recall_texts) and the facts' (_fact_text), in ONE cache, so the prune
    below never throws one kind away to make room for the other. Returns the
    embedder id the cache is keyed by.

    A text is embedded only when it is new (a new fact, a new topic); the
    vectors survive a restart in _RECALL_FILE (see the notes above it). Past
    _RECALL_INLINE_MAX missing texts they are embedded in the background, and
    a search meanwhile skips what has no vector yet."""
    global _RECALL_VECS, _recall_warming
    emb = _get_embedder()
    eid = _emb_id(emb)
    persist = _persistable(emb)
    if per is None:
        per = {nd.keyword: _recall_texts(graph, nd) for nd in graph.nodes}
    facts = {t for f in getattr(graph, "facts", {}).values() if f["status"] == "active"
             for t in (_fact_text(f), f.get("situation")) if t}   # the situation: deja_vu's own text
    texts = {t for ts in per.values() for t in ts} | facts
    _RECALL_LIVE[id(graph)] = texts
    keep = set().union(*_RECALL_LIVE.values())
    # Facts first: the recall reads facts, and with a cold cache it waited for
    # every node text too (44 s on a 137-text graph, 2026-11-08).
    missing = sorted((t for t in texts if (eid, t) not in _RECALL_VECS),
                     key=lambda t: (t not in facts, len(t)))
    if missing and persist:
        disk = _recall_from_disk()
        for t in missing:
            v = disk.get(hashlib.sha1(t.encode()).digest())
            if v is not None:
                _RECALL_VECS[(eid, t)] = v
        missing = [t for t in missing if (eid, t) not in _RECALL_VECS]
    if missing and len(missing) <= _RECALL_INLINE_MAX:
        _embed_recall(emb, eid, missing)
        if persist:
            _recall_to_disk(eid, keep)
    elif missing and not _recall_warming:
        _recall_warming = True

        def _warm():
            global _recall_warming
            try:
                _embed_recall(emb, eid, missing)
                if persist:
                    _recall_to_disk(eid, keep)
            finally:
                _recall_warming = False
        threading.Thread(target=_warm, name="recall-warm", daemon=True).start()
    if not _recall_warming and len(_RECALL_VECS) > 2 * len(keep) + 1000:
        # old facts and texts no graph in use has any more: drop them
        _RECALL_VECS = {k: v for k, v in _RECALL_VECS.items() if k[1] in keep}
    return eid


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", _fold_accents(text).lower()))


# STOP_WORDS lacks these: the extractor drops every word of 2 letters by length,
# the naming must not (`gm`, `db` are concepts).
_IGNORED = frozenset(STOP_WORDS | {"di", "da", "ed", "ad", "od", "nell", "dell", "sull", "all", "dall", "sul", "sulla"})
_IGNORED_FILE = "_ignored_words.txt"
_ignored_cache: tuple = ("", 0, frozenset())


def _ignored_words() -> frozenset:
    """The words that never name a concept on their own: the built-in list plus
    the user's file in the graphs folder (one word per line, # for a comment),
    read again when it changes. No word is learned by frequency: measured
    2026-11-25 on 1207 real messages, the frequent words that are no concept by
    themselves include `gm`, `gray`, `matter`, `desktop`, `test`, `db`."""
    global _ignored_cache
    d = getattr(getattr(_S(), "_g", None), "_graphs_dir", None)
    if not d:
        return _IGNORED
    path = os.path.join(d, _IGNORED_FILE)
    try:
        stamp = os.stat(path).st_mtime_ns
        if _ignored_cache[:2] != (path, stamp):
            with open(path, encoding="utf-8-sig") as fh:
                extra = set().union(*(_words(ln.split("#", 1)[0]) for ln in fh))
            _ignored_cache = (path, stamp, _IGNORED | extra)
    except (OSError, ValueError):
        return _IGNORED
    return _ignored_cache[2]


def _names(concept: str, words: set[str], ignored: "frozenset | None" = None) -> bool:
    """The message names ``concept`` when one of its words is a word of the
    message, or the start of one: an Italian verb or a plural (wheel -> wheels,
    push -> pushiamo, commit -> committare, committiamo). A stem of 5+ letters
    takes any ending; a shorter one up to 4 letters, so `test` does not reach
    every word that starts with it. (3 letters missed "committare": a usage
    test on 2026-11-08 lost the habit about commits that way.)"""
    parts = [w for w in _words(concept) if len(w) >= 2]
    # `di` named soglia-di-richiamo and `del` hover-prima-del-clic (live,
    # 2026-11-25). A concept made only of such words keeps them: else no
    # message could ever name it.
    # `ignored`: read once per search by the caller (a stat per concept is slow).
    ignored = _ignored_words() if ignored is None else ignored
    parts = [w for w in parts if w not in ignored] or parts
    return any(w in words or any(
        t.startswith(w) and (len(w) >= 5 or (len(w) >= 3 and len(t) - len(w) <= 4))
        for t in words)
        for w in parts)


def _names_whole(concept: str, words: set[str]) -> bool:
    """Every word of ``concept`` is named, not one of them: the procedure bonus
    on real messages (2026-11-17) fired on "test" for `test suite` and on "user"
    for `computer-use`, and pushed a profiling procedure into 11 of 209 turns."""
    return all(_names(w, words, frozenset()) for w in _words(concept) if len(w) >= 2)


@functools.lru_cache(maxsize=16384)
def _lex_keys(text: str) -> frozenset:
    """Words of 3+ characters, plus the 5-letter stem of the longer ones
    (install / installer / installano share ``insta*``). Bare numbers are out.
    Cached: a fact's text does not change, and folding the accents of every
    fact on every call was the second cost of a recall (profiled 02/12)."""
    ws = {w for w in _words(text) if len(w) >= 3 and not w.isdigit()}
    return frozenset(ws | {w[:5] + "*" for w in ws if len(w) >= 5})


def _lexical(query: str, facts: list) -> dict:
    """fact id -> 0..1: how much of the message's own rare wording a fact carries.

    The vector misses the fact a message only QUOTES: "serve un install.ps1
    -Force" ranked the fact about `install.ps1 -Force` 6th (bench v2, m16). Each
    message word found in a fact weighs its IDF over the active facts, so a word
    every fact has ("neuron" in this graph) weighs almost nothing; three words
    that a single fact has are a full score."""
    keys = {f["id"]: _lex_keys(_fact_text(f)) for f in facts}
    has = lambda t, ks: t in ks or (len(t) >= 5 and t[:5] + "*" in ks)  # noqa: E731
    n, idf = len(facts), {}
    for t in (w for w in _words(query) if len(w) >= 3 and not w.isdigit()):
        df = sum(1 for ks in keys.values() if has(t, ks))
        if df:
            idf[t] = math.log(1 + n / df)
    full = 3 * math.log(1 + n)
    return {fid: min(1.0, sum(v for t, v in idf.items() if has(t, ks)) / full)
            for fid, ks in keys.items()}


# Experiment 2026-11-28: the named bonus scaled by the concept's rarity,
# (log(N/df) / log(N)) ** NAMED_IDF over the ranked pool. 5 of the bench's 16
# noisy facts came in on 'neuron', the product's name, named in most messages.
# 0 = off (flat bonus, as before). Bench 2026-11-28, message mode, 0 -> 1.5:
# recall.json 64% -> 67%, noise 0.73 -> 0.64; recall_en_all 61% -> 67%, 0.82 -> 0.59;
# recall_proc 70% = 70%, 0.43 -> 0.36; off-topic 0 everywhere; 2 gives the same
# but on English noise 0.55. The replay at 1.5 changed 699 of 1294 real
# recalls and a read sample got worse (ADR-022: the bench said better), so the
# blind judgment decided (2026-12-02): on 30 changed recalls of 300 (112
# changed, procedures shown 74 -> 70), shown as shuffled X/Y with the key
# opened after the verdicts, 1.5 was better 9 times, worse 3 (one off-topic
# fact more), the same 18. On by default; NEURON_NAMED_IDF=0 turns it off.
NAMED_IDF = float(os.environ.get("NEURON_NAMED_IDF", "1.5"))


def _concept_rarity(facts) -> dict:
    """concept -> (log(N/df) / log(N)) ** NAMED_IDF, in (0, 1]: 1 for a concept
    of one fact, toward 0 for one that indexes every fact."""
    import math
    n = len(facts)
    if n < 2:
        return {}
    df: dict = {}
    for f in facts:
        for c in set(f["concepts"]):
            df[c] = df.get(c, 0) + 1
    return {c: max(math.log(n / d) / math.log(n), 0.01) ** NAMED_IDF for c, d in df.items()}


def _search_facts(query: str, graph, k: int, min_score: float,
                  named_bonus: float, delta: float = 1.0,
                  embed=None, newer: bool = False,
                  exclude=frozenset(), lex: float = 0.0,
                  proc: float = 0.0,
                  idf_pool: "list | None" = None,
                  unnamed: float = 0.0, around: str = "") -> list[tuple[dict, float, str]]:
    """ADR-015 D7: the facts that answer a message, not the nodes near it.

    Score = cosine(message, `concepts. sentence`) + ``named_bonus`` when the
    message names one of the fact's concepts. The vector finds the fact that
    resembles the message; the bonus finds the one the message only names
    ("TUTTI usano Turso" against the fact about Turso in local). An ABSOLUTE
    floor, ``min_score``: below it nothing comes back, even with slots free.
    Then a relative cut, ``delta`` from the best: on a hub concept every fact
    gets the bonus, and the one about selectors rode in on a question about
    HTTP errors.

    Tuned on bench/recall.json v1 (2026-11-08), K=3: vector alone at 0.40 found
    16/31 expected facts; with a 0.20 bonus 19/31, 12/20 messages complete, 1.30
    unexpected facts per message; with delta 0.15, 17/31, 12/20 and 0.50. No
    fact on the 5 off-topic messages anywhere from 0.35 up (their best: 0.29).
    Returns ``(fact, score, concept)`` best first; ``concept`` is the first one
    the message names, else the fact's first.

    ``lex`` (2026-11-16): weight of the wording shared with the message
    (_lexical), added before the floor and the cut. At 0.15, K=2, on bench v2
    and both English sets: no expected fact lost, 2 more found on the English
    ones (17 -> 19 of 33), unexpected facts per message 0.73 -> 0.59-0.64. From
    0.25 up it starts trading one expected fact for another (m16 k4 in, m12 k5 out).

    ``proc`` (ADR-022 D2): added to a ``procedure`` fact when the message names
    one of its concepts whole (_names_whole), on top of ``named_bonus``. A
    procedure is wanted when the task is named, and it lost to the progress and
    habit facts sharing the same concept ("commit and push" brought the release
    history, not the gate). On bench/recall_proc.json, K=2: 9/20 -> 12/20
    expected found, noise 1.0 -> 0.5 per message, off-topic 0; the same from
    0.20 to 0.30 (a plateau), less below 0.15. On 209 real messages over a copy
    of the real memory, judged blind: 5 better, 1 worse (ADR-022).

    ``unnamed`` (2026-12-05): taken off a fact when the message and ``around``
    (the previous exchange: the hook reads it, the embedding never sees it)
    name all the words of none of its concepts (_names_whole). Named concepts
    were the strongest precision signal on 200 real messages judged blind:
    useful 18-21% when named, 2-3% when not. At 0.10 useful/useless went
    77/370 -> 80/272, held out 56/167 vs 55/222; on the message alone 71/254.

    ``embed``: one function for the query AND every fact (no cache), when the
    caller's embedding is not this module's: a test pins the rule with fixed
    vectors, and they must never be compared with the model's."""
    active = [f for f in getattr(graph, "facts", {}).values() if f["status"] == "active"]
    if not active or not query.strip():
        return []
    if embed is None:
        eid = _ensure_recall_vecs(graph)
        q = _get_embedding(query)
        vec = lambda f: _RECALL_VECS.get((eid, _fact_text(f)))  # noqa: E731
    else:
        q = embed(query)
        vec = lambda f: embed(_fact_text(f))  # noqa: E731
    words, ignored = _words(query), _ignored_words()
    # `idf_pool`: every fact the caller ranks together (a project's and the
    # user's): a word's rarity over a 49-fact pool alone doubled its weight.
    worded = _lexical(query, idf_pool or active) if lex else {}
    rare = _concept_rarity(idf_pool or active) if NAMED_IDF > 0 else {}
    said = words | _words(around) if unnamed else words
    import numpy as np
    pairs = [(f, v) for f in active if (v := vec(f)) is not None]     # None: still warming
    arrs = [_as_np((eid, _fact_text(f)), v) if embed is None else np.asarray(v, dtype=np.float64)
            for f, v in pairs]
    dots = (np.stack(arrs) @ np.asarray(q, dtype=np.float64)).tolist() if arrs else []
    out = []
    for (f, v), dot in zip(pairs, dots):
        named = [c for c in f["concepts"] if _names(c, words, ignored)]
        bonus = named_bonus * max((rare.get(c, 1.0) for c in named), default=1.0) if rare else named_bonus
        score = (dot + (bonus if named else 0.0)
                 + lex * worded.get(f["id"], 0.0)
                 + (proc if f["kind"] == "procedure" and any(_names_whole(c, words) for c in named) else 0.0)
                 - (unnamed if unnamed and not any(_names_whole(c, said) for c in f["concepts"]) else 0.0))
        if score >= min_score:
            out.append((f, round(score, 4),
                        named[0] if named else (f["concepts"][0] if f["concepts"] else "")))
    out.sort(key=lambda x: -x[1])
    # `exclude` (seen in this session) goes before the cut, the window stays
    # relative to the best of ALL: a seen fact on top does not let weak ones in.
    hits = [h for h in out if h[1] >= out[0][1] - delta and h[0]["id"] not in exclude][:k] if out else []
    return _with_newer(hits, out, vec, exclude) if newer else hits


NEWER_MIN_SIM = _sim(0.60)   # how close a later fact must be to an earlier one to update it


def _with_newer(hits: list, pool: list, vec, exclude=frozenset()) -> list:
    """The latest word on a subject (ADR-015, consequentiality in the recall).

    A fact that is updated without `supersedes` stays active, and it usually
    resembles the question MORE than its update: live 2026-11-10, "where does
    GM's memory live?" scored the 9/11 answer 0.91 and the 10/11 one 0.53,
    fifth, out of the window. The two contradict, so they are not alike (0.58)
    and the write-time check (D6) never flagged them.

    For the first hit that has one, the closest LATER fact in `pool`
    (above the floor already) sharing a concept and at least NEWER_MIN_SIM
    alike goes in right BEFORE it: both stay, in order, and the model reads
    the sequence. One per answer: measured on 8 real messages it fired 3 times,
    every time on a real update; on bench v2, 0.60 adds 0.09 noise per message
    and loses no recall (0.55: 0.14)."""
    shown = {h[0]["id"] for h in hits} | set(exclude)
    when = lambda f: (f.get("turn") or 0, f.get("created_at") or "")  # noqa: E731
    for i, (f, _sc, _kw) in enumerate(hits):
        vf, best = vec(f), None
        for n, nsc, nkw in pool:
            if (n["id"] in shown or when(n) <= when(f)
                    or not set(n["concepts"]) & set(f["concepts"])):
                continue
            vn = vec(n)
            sim = sum(a * b for a, b in zip(vf, vn)) if vf is not None and vn is not None else 0.0
            if sim >= NEWER_MIN_SIM and (best is None or sim > best[3]):
                best = (n, nsc, nkw, sim)
        if best:
            # Before every earlier fact on its subject, not only the one it matched.
            n = best[0]
            pos = next((j for j, (h, _s, _k) in enumerate(hits)
                        if when(n) > when(h) and set(n["concepts"]) & set(h["concepts"])), i)
            return hits[:pos] + [best[:3]] + hits[pos:]
    return hits


def _search_recall(query: str, top_n: int, graph) -> list[tuple[str, float]]:
    """Nodes ranked by what they know, not by their name: each node scores its
    best text (see _recall_texts).

    `_search_embeddings` compares the query with the vector of the node's NAME:
    a sentence like "il python lanciato dal repo importa i pacchetti sbagliati"
    against the label `cwd-shadowing`. The name vector stays as it is for
    dedup, which compares a keyword with a keyword: a vector full of facts
    would make two different concepts look alike again.

    Measured with the full pre_turn on a copy of the real `ai` graph
    (2026-11-04), 18 questions on topic and 12 off topic, threshold 0.43:
    name only 3/14 on an earlier set; name+topic+facts in one text 10/18 found
    and 8/12 suppressed; one text per fact 14/18 and 8/12.

    A text is embedded only when it is new (a new fact, a new topic); the
    vectors survive a restart in _RECALL_FILE (see the notes above it)."""
    per = {nd.keyword: _recall_texts(graph, nd) for nd in graph.nodes}
    eid = _ensure_recall_vecs(graph, per)
    q = _get_embedding(query)
    # One matrix product: the Python dot products were 27M multiplications per
    # 5 pre_turns at 1211 nodes (profiled 02/12, the top cost of a recall).
    # float64 like the Python sum, so the rounded scores do not move.
    import numpy as np
    if len(_RECALL_NP) > 2 * len(_RECALL_VECS) + 1000:
        _RECALL_NP.clear()       # texts no graph uses any more
    keys, rows = [], []
    for kw, ts in per.items():
        for t in ts:
            k = (eid, t)
            raw = _RECALL_VECS.get(k)
            if raw is None:      # while warming, a text not embedded yet is skipped
                continue
            keys.append(kw)
            rows.append(_as_np(k, raw))
    if not rows:
        return []
    sims = (np.stack(rows) @ np.asarray(q, dtype=np.float64)).tolist()
    best: dict = {}
    for kw, s in zip(keys, sims):
        if kw not in best or s > best[kw]:
            best[kw] = s
    scores = [(kw, round(s, 4)) for kw, s in best.items()]
    scores.sort(key=lambda x: -x[1])
    return scores[:top_n]


# ---------------------------------------------------------------------------
# Domain refinement
# ---------------------------------------------------------------------------


def _normalize_domain(domain: str) -> str:
    """Normalize domain name: lowercase, alias mapping, strip noise."""
    cleaned = domain.lower().strip().replace("-", "").replace(" ", "")
    return DOMAIN_ALIASES.get(cleaned, DOMAIN_ALIASES.get(domain.lower(), domain.lower()))


# ---------------------------------------------------------------------------
# Cross-context recall (READ-ONLY)
# ---------------------------------------------------------------------------
# Perche' esiste. I contesti erano compartimenti stagni nei fatti, non nelle
# intenzioni: i drift link nascono solo per OMONIMIA ESATTA fra due grafi
# caricati (server.py, form_drift_link su `kw, kw`), e keyword scritte bene —
# concettuali, specifiche, come il tool stesso chiede — non si ripetono fra
# domini. Misurato su uno store reale: 191 keyword in `ai`, 144 in `default`,
# ZERO in comune. Il canale c'era e non poteva scattare.
#
# Questa e' la meta' in LETTURA, e solo quella: nessun link viene creato, niente
# tocca il disco. Se la soglia e' sbagliata si cambia una variabile d'ambiente e
# non resta traccia nel grafo — al contrario di un drift scritto a tappeto, che
# poi va ripulito. La promozione a link persistente, se mai, spetta a `confirm`:
# solo i ponti che sono serviti davvero meritano di sopravvivere al turno.
#
# Costo, misurato: ~0.9 ms per grafo via `vector_distance_cos` nativo, contro i
# 7.5 ms dell'embedding della query che si paga comunque. Quattro contesti in
# piu' stanno sotto il rumore.
#
# Richiede il tier vettoriale SQL: senza (sqlite3 puro dopo un degrado L2) la
# funzione tace invece di caricare in Python i vettori di ogni grafo. Un extra
# di richiamo non giustifica una scansione lineare su tutto lo store.
CROSS_ENABLED = os.environ.get(
    "NEURON_CROSS_CONTEXT", "1").strip().lower() not in ("0", "false", "no", "off")
# Alta di proposito. Il refine-domain usa 0.3, ma quello sceglie fra domini gia'
# candidati; qui si pesca a strascico in archivi che non c'entrano, e il codice
# stesso definisce i drift "the noisiest". Meglio due ponti veri che dieci forse.
CROSS_SIM = float(os.environ.get("NEURON_CROSS_SIM") or _sim(0.55))
CROSS_TOP_N = int(os.environ.get("NEURON_CROSS_TOP_N", "2"))
# A concept of another context is shown only when the message is closer to it
# than an empty one is. Short names attract any short text ('ollama' scored 0.70
# on "va bene, procedi pure"). Measured 2026-11-28, 219 concepts of the other
# contexts, 20 acks vs the 340 real turns of turns.jsonl: margin 0.15 over these
# phrases cut the acks with a hint 17 -> 6 and the real turns 81 -> 80; 0.35
# reached 1 ack but 49 real. 0 turns it off. A concept the message NAMES passes
# anyway: the vector cannot tell "come configuro ollama" (0.670 on 'ollama')
# from "va bene" (0.712), measured live the same day; the words can.
CROSS_NEUTRAL_MARGIN = float(os.environ.get("NEURON_CROSS_NEUTRAL_MARGIN") or _gap(0.15))
_NEUTRAL_PHRASES = ("ok va bene procedi", "si grazie", "perfetto continua", "va bene")
_neutral_vecs: list = []


def _neutral_sim(blob) -> float:
    """How close a concept's stored vector is to a message that says nothing."""
    if CROSS_NEUTRAL_MARGIN <= 0:
        return -1.0
    if not _neutral_vecs:
        _neutral_vecs.extend(_get_embedding(p) for p in _NEUTRAL_PHRASES)
    v = unpack_vector(bytes(blob))
    # Another width is another model: not comparable, so as close as can be
    # (the concept is dropped), never a cosine over a truncated vector.
    return max((sum(a * b for a, b in zip(v, n)) for n in _neutral_vecs if len(n) == len(v)), default=1.0)


def cross_context_matches(query_vec, active_ctx: str, graphs_dir: str,
                          top_n: int = 0, threshold: float = 0.0,
                          words: "set | None" = None) -> list[tuple]:
    """Similar concepts that live in OTHER contexts. Returns [(ctx, keyword, sim)].

    Queries the `graph_*.db` files by path, without instantiating the Graphs:
    it needs the `node_vectors` rows, not each context's working memory.
    pyturso's exclusive lock is no problem here — it holds across processes,
    and these opens are all in the current one, exactly as `resolve_chain`
    already keeps current and default open together.

    Best-effort by construction: any error on a context skips it. It is a
    recall extra and must never make a pre_turn fail.
    """
    import glob
    if not CROSS_ENABLED or not query_vec:
        return []
    # On the Turso Cloud tier the local graph files are stale snapshots:
    # cross-context recall over them surfaces fossils, not other contexts'
    # real state. Read-only extra — better honest-empty than wrong.
    try:
        from neuron import db as _db
        if getattr(_db, "REMOTE_TURSO", False):
            return []
    except Exception:  # noqa: BLE001
        pass
    top_n = top_n or CROSS_TOP_N
    threshold = threshold or CROSS_SIM
    s = _S()
    active_file = os.path.basename(
        os.path.join(graphs_dir,
                      f"graph_{active_ctx.replace('/', '__') if active_ctx != 'default' else 'default'}.db"))
    query_blob = pack_vector(query_vec)
    out: list[tuple] = []
    for db in sorted(glob.glob(os.path.join(graphs_dir, "graph_*.db"))):
        base = os.path.basename(db)
        # self/<model>: the model's own graph is never another project (SELF)
        if base == active_file or base.startswith("graph_self__") or not _sqlite_usable(db):
            continue
        ctx = base[len("graph_"):-len(".db")].replace("__", "/")
        try:
            conn = s._db.connect_local(db)
            try:
                # Only concepts that index an active fact (ADR-015): a bare name
                # has nothing to give after a switch. Live 2026-11-08: `default`
                # held 125 such names of 127, and "pro e contro?" was routed
                # there on `cosa` (0.59), "ok procedi" on `qualsiasi` (0.74).
                rows = conn.execute(
                    "SELECT keyword, sim, embedding FROM ("
                    "  SELECT keyword, embedding, 1.0 - vector_distance_cos(embedding, ?) AS sim "
                    "  FROM node_vectors v WHERE EXISTS ("
                    "    SELECT 1 FROM fact_concepts fc JOIN facts f"
                    "      ON f.context = fc.context AND f.id = fc.fact_id"
                    "    WHERE fc.context = v.context AND fc.keyword = v.keyword"
                    "      AND f.status = 'active')"
                    ") WHERE sim > ? ORDER BY sim DESC LIMIT ?",
                    (query_blob, threshold, top_n + 8),
                ).fetchall()
            finally:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass
            out.extend((ctx, kw, round(float(sim), 4)) for kw, sim, emb in rows
                       if set(re.findall(r"\w+", kw.lower())) <= (words or set())
                       or float(sim) - _neutral_sim(emb) > CROSS_NEUTRAL_MARGIN)
        except Exception as e:  # noqa: BLE001 — motore senza vector SQL, file in uso, ...
            log.debug("cross-context search skipped %s: %s", ctx, e)
    out.sort(key=lambda r: -r[2])
    return out[:top_n]
