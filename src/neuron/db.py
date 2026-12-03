"""Unified database connection layer for Neuron.

Three tiers, in order of preference:

1. **Remote Turso (cloud)** — when ``TURSO_DATABASE_URL`` and ``TURSO_AUTH_TOKEN``
   are set, connects to a real Turso cloud database over libsql-client (HTTP).
   This is what makes memory survive across machines/sessions, not just on
   one local file. ``vector_distance_cos()`` runs server-side on Turso itself.
2. **Local pyturso engine** — embedded libSQL-compatible engine, native
   ``vector_distance_cos()``, but persists to a local file only (no cloud
   sync). Used when pyturso is installed but no Turso cloud credentials are
   configured.
3. **Stdlib sqlite3** — last-resort fallback, no native vector search (the
   code falls back to a Python-side cosine similarity loop in that case).

Every call site in the codebase should go through ``connect()`` here instead
of importing sqlite3/turso directly, so the three tiers stay interchangeable.

**Caution:** ``TURSO_DATABASE_URL`` / ``TURSO_AUTH_TOKEN`` are read from
``os.environ`` **at import time** (module level). Setting them after ``db`` is
imported has no effect. Set them before importing any ``neuron`` module, or use
``neuron._env.load_dotenv_once()`` which runs first from ``neuron/__init__.py``.
"""

from __future__ import annotations

import os
import re as _re
import sqlite3 as _sqlite3
import threading as _threading
import time as _time
from pathlib import Path
from typing import Any, Sequence

from neuron._env import sanitize_credential

__all__ = [
    "connect", "connect_local", "RemoteTursoConnection",
    "REMOTE_TURSO", "ENGINE_NAME", "VECTOR_SQL_SUPPORTED",
    "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN",
    "DEGRADED_PATHS", "route",
]


TURSO_DATABASE_URL = sanitize_credential(os.environ.get("TURSO_DATABASE_URL", ""))
TURSO_AUTH_TOKEN = sanitize_credential(os.environ.get("TURSO_AUTH_TOKEN", ""))
REMOTE_TURSO = bool(TURSO_DATABASE_URL and TURSO_AUTH_TOKEN)

try:
    import turso as _local_turso
    LOCAL_TURSO_ENGINE = True
except ImportError:
    _local_turso = None
    LOCAL_TURSO_ENGINE = False

# Multi-process WAL (pyturso >= 0.8). On Windows only the IOCP backend can
# coordinate a shared WAL; the default one refuses the feature. EVERY opener of
# a file must pass the same flags: one without them takes the exclusive lock and
# does not coordinate. Verified 2026-10-18: two writers x 300 inserts, 600 rows,
# integrity ok, sqlite3 mode=ro reads it. keep-in-sync with NeuRAG/db.py and
# gray_matter/bridges.py.
TURSO_OPEN_KW = ({"vfs": "experimental_win_iocp", "experimental_features": "multiprocess_wal"}
                 if os.name == "nt" else {})
# Turso's busy_timeout defaults to 0: a writer that finds the WAL taken fails
# at once with "database is locked". sqlite3 waits 5 s by default; match it.
TURSO_BUSY_TIMEOUT_MS = 5000

if REMOTE_TURSO:
    try:
        import libsql_client
    except ImportError:
        # Cloud creds are set but the 'cloud' extra (libsql-client) isn't
        # installed. Don't crash the whole server on import — degrade to the
        # local engine and tell the user how to enable cloud. This is exactly
        # the case that killed the bridge on a fresh install.
        import sys as _sys
        print(
            "neuron: TURSO_DATABASE_URL/TOKEN are set but the 'cloud' extra is "
            "not installed, so the cloud tier is unavailable. Falling back to the "
            "local engine. To enable cloud, install libsql-client:\n"
            "        pip install \"neuron[cloud]\"\n"
            "  (or use the Neuron Control Center -> Turso -> Connect).",
            file=_sys.stderr,
        )
        libsql_client = None  # type: ignore[assignment]
        REMOTE_TURSO = False
else:
    libsql_client = None  # type: ignore[assignment]

# Native SQL vector_distance_cos() is available whenever we're talking to an
# actual Turso/libSQL engine, local or remote — not with plain sqlite3.
VECTOR_SQL_SUPPORTED = REMOTE_TURSO or LOCAL_TURSO_ENGINE

ENGINE_NAME = "Turso (cloud)" if REMOTE_TURSO else ("Turso (local)" if LOCAL_TURSO_ENGINE else "SQLite")

# Files whose connection fell back to sqlite3 via the L2 guard. The degrade
# changes WHICH engine answers — native vector-SQL is gone for those calls — so
# it is state that changes behaviour, and until now it was announced only on
# stderr, where no caller of the tool ever looks. `route()` puts it where the
# answer is read.
DEGRADED_PATHS: set = set()


def route() -> str:
    """Compact tag for the path this process is actually answering through.

    Goes in the status line of every pre_turn: the nominal routes are boring on
    purpose, the degraded one is meant to be noticed. A tool that can silently
    change the engine under you owes you that word.
    """
    if DEGRADED_PATHS:
        # Name the files. The flag is process-global but the degrade is
        # per-path: one stale entry — a context nobody reopens — made the whole
        # status line say "degraded" while the ACTIVE graph was happily on
        # Turso. That ambiguity cost a full afternoon of bisecting the wrong
        # thing; the filename would have answered it in a second.
        names = ",".join(sorted(os.path.basename(x) for x in DEGRADED_PATHS))
        return f"sqlite!degraded({names})"
    if REMOTE_TURSO:
        return "turso-cloud"
    if LOCAL_TURSO_ENGINE:
        return "turso-local"
    return "sqlite"

# Session-level PRAGMAs are meaningless against a remote HTTP database — the
# server manages its own journaling/sync. Introspective PRAGMAs like
# table_info still need to reach the server, so only no-op these specific ones.
_REMOTE_NOOP_PRAGMAS = ("journal_mode", "synchronous", "foreign_keys")

# Statements that MODIFY the store. Used to decide, inside an open transaction,
# whether to buffer a statement (writes) or run it immediately (reads must return
# their rows right away — e.g. reconcile's "which rows exist" SELECT).
_WRITE_PREFIXES = ("insert", "update", "delete", "replace", "create", "alter", "drop")

# Minimum file size in bytes for a SQLite file to be considered valid.
# Used by search.py and registry.py to skip corrupt/empty files.
SQLITE_MIN_VALID_SIZE = 512


def _is_write_sql(sql: str) -> bool:
    head = sql.lstrip()
    if not head:
        return False
    return head.split(None, 1)[0].lower() in _WRITE_PREFIXES


def connect_read_only(path: str):
    """Open a graph file with sqlite3 for READING while a libSQL worker may hold it.

    A plain ``sqlite3.connect`` on a live WAL database is not a passive reader:
    on ``close()`` it believes it is the last connection, checkpoints, and
    DELETES the ``-wal`` file. The worker keeps writing to a file that no longer
    exists and every commit from then on is lost — reproduced 2026-09-12:
    three turns "saved" and gone after a clean restart. ``mode=ro`` never
    checkpoints, so the WAL stays where the worker left it. Diagnostics,
    consoles, scripts: this is the only way to open a graph you did not lock.
    """
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return _sqlite3.connect(uri, uri=True)


class _ReadOnlyConn:
    """sqlite3 connection that names the reason a write is refused.

    ``mode=ro`` already fails writes, but with "attempt to write a readonly
    database" — true and useless. The real reason is another process: say so,
    and say what to do.
    """
    def __init__(self, conn, path: str):
        self._conn, self._path = conn, path

    def _refuse(self, sql: str) -> None:
        if _is_write_sql(sql):
            raise _sqlite3.OperationalError(
                f"neuron: '{os.path.basename(self._path)}' is open in another process "
                f"(exclusive lock); this process is read-only. One writer per graph: "
                f"close the other client, or put Gray-Matter in front as the single "
                f"writer. A second writer would delete the first one's WAL.")

    def execute(self, sql, *a, **k):
        self._refuse(sql)
        return self._conn.execute(sql, *a, **k)

    def executemany(self, sql, *a, **k):
        self._refuse(sql)
        return self._conn.executemany(sql, *a, **k)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _with_retry(fn, *, attempts: int = 4, base_delay: float = 0.4,
                on_retry=None):
    """Run ``fn`` with exponential backoff on transient remote failures (P5).

    Only ever wraps atomic units — client creation and a single ``batch()`` (which
    is all-or-nothing) — so a retry can never double-apply a partially-written
    save. Re-raises the last error if every attempt fails.

    ``on_retry`` (T76): called between attempts — used to RECREATE a dead client
    before retrying. Without it, a dropped WebSocket/HTTP session made every
    retry fail on the same corpse: the connection object never healed, so after
    an idle disconnect nothing was ever written again.
    """
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # transient network / server errors
            last = e
            if i == attempts - 1:
                raise
            _time.sleep(base_delay * (2 ** i))
            if on_retry is not None:
                try:
                    on_retry()
                except Exception:
                    pass  # reconnect itself failing → next attempt raises anyway
    raise last  # pragma: no cover (loop always returns or raises above)


def _url_candidates(url: str) -> list[str]:
    """Connection URLs to try, in order (T76).

    WebSocket schemes (``libsql://``/``wss://``/``ws://``) keep a long-lived
    socket that some endpoints/proxies silently drop after idle; the
    ``https://`` (Hrana-over-HTTP) form is stateless per request. Try the
    user's URL first, then fall back to its HTTP twin.
    """
    out = [url]
    for prefix in ("libsql://", "wss://", "ws://"):
        if url.startswith(prefix):
            out.append("https://" + url[len(prefix):])
            break
    return out


class _RemoteCursor:
    """Thin sqlite3-cursor-like wrapper around a libsql_client ResultSet.

    ``buffered=True`` marks a write that was appended to an open transaction's
    buffer rather than executed — it has no rows, so fetch* return empty.
    """

    def __init__(self, conn: "RemoteTursoConnection", buffered: bool = False) -> None:
        self._conn = conn
        self._result: Any = None
        self._buffered = buffered

    def _is_noop_pragma(self, sql: str) -> bool:
        s = sql.strip().lower()
        if not s.startswith("pragma"):
            return False
        return any(p in s for p in _REMOTE_NOOP_PRAGMAS) and "table_info" not in s

    def execute(self, sql: str, params: Sequence[Any] = ()) -> "_RemoteCursor":
        if self._is_noop_pragma(sql):
            self._result = None
            return self
        self._result = self._conn._client.execute(sql, list(params) if params else None)
        return self

    def fetchall(self) -> list[tuple]:
        if self._result is None:
            return []
        return [tuple(row.astuple()) for row in self._result.rows]

    def fetchone(self) -> tuple | None:
        rows = self.fetchall()
        return rows[0] if rows else None

    def __iter__(self):
        return iter(self.fetchall())


class RemoteTursoConnection:
    """sqlite3-compatible facade over a remote Turso (libSQL) cloud database.

    Transactions (P2): ``begin()`` opens a buffer; subsequent WRITE statements are
    collected instead of executed, while reads still run immediately (so mid-save
    SELECTs see committed state). ``commit()`` flushes the whole buffer as ONE
    ``batch()`` — a single all-or-nothing transaction, so a concurrent reader never
    observes a half-applied save. Without an open transaction, behaviour is the
    per-statement autocommit as before.
    """

    def __init__(self, url: str, auth_token: str) -> None:
        self._auth_token = auth_token
        self._urls = _url_candidates(url)
        self._url_idx = 0
        self._client = self._create_client()
        self._tx: "list | None" = None   # buffered Statements while a tx is open

    # -- connection lifecycle (T76) ------------------------------------------
    def _create_client(self):
        """Create the libsql client, falling back across URL transports.

        A ``libsql://`` (WebSocket) endpoint that rejects/drops the sync client
        is retried on its ``https://`` twin; whichever works becomes the
        preferred transport for the rest of this connection's life.
        """
        last: Exception | None = None
        for i in range(self._url_idx, len(self._urls)):
            try:
                client = _with_retry(
                    lambda u=self._urls[i]: libsql_client.create_client_sync(
                        url=u, auth_token=self._auth_token),
                    attempts=2)
                self._url_idx = i
                return client
            except Exception as e:
                last = e
        raise last  # every transport failed

    def _reconnect(self) -> None:
        """Drop the (presumed dead) client and build a fresh one.

        Called between retry attempts: after an idle disconnect the old client
        object never recovers, so retrying on it is pointless — this is what
        used to make the store silently stop persisting turns.
        """
        try:
            self._client.close()
        except Exception:
            pass
        self._client = self._create_client()

    def ping(self) -> bool:
        """Cheap health check (``SELECT 1``) with one reconnect attempt."""
        for _ in range(2):
            try:
                self._client.execute("SELECT 1")
                return True
            except Exception:
                try:
                    self._reconnect()
                except Exception:
                    return False
        return False

    # -- transaction control ------------------------------------------------
    def begin(self) -> None:
        self._tx = []

    def rollback(self) -> None:
        self._tx = None   # nothing was sent yet; just drop the buffer

    def commit(self) -> None:
        if self._tx is None:
            return        # no open tx (autocommit path) — nothing to flush
        stmts, self._tx = self._tx, None
        if stmts:
            _with_retry(lambda: self._client.batch(stmts),
                        on_retry=self._reconnect)

    # -- statement execution ------------------------------------------------
    def execute(self, sql: str, params: Sequence[Any] = ()) -> _RemoteCursor:
        if self._tx is not None and _is_write_sql(sql):
            self._tx.append(libsql_client.Statement(sql, list(params) if params else None))
            return _RemoteCursor(self, buffered=True)
        return _with_retry(lambda: _RemoteCursor(self).execute(sql, params),
                           on_retry=self._reconnect)

    def executemany(self, sql: str, seq_of_params: Sequence[Sequence[Any]]) -> _RemoteCursor:
        stmts = [libsql_client.Statement(sql, list(p)) for p in seq_of_params]
        if self._tx is not None:
            self._tx.extend(stmts)          # join the open transaction
            return _RemoteCursor(self, buffered=True)
        if stmts:
            _with_retry(lambda: self._client.batch(stmts),   # own atomic batch
                        on_retry=self._reconnect)
        return _RemoteCursor(self)

    def executescript(self, script: str) -> None:
        for s in _split_sql(script):
            self.execute(s)

    def close(self) -> None:
        self._client.close()


# A malformed store surfaces under several spellings depending on which tier
# opened it (pyturso vs sqlite3) and how far the header got parsed.
_CORRUPT_MARKERS = (
    "file is not a database",
    "database disk image is malformed",
    "invalid page size",
    "malformed database schema",
)


def corrupt_store_hint(exc: BaseException, path: str = "") -> str:
    """A sentence naming the cause and the cure, or "" if this is another error.

    A corrupt graph.db reaches the user as a bare
    ``DatabaseError: file is not a database``. That names the symptom, points at
    no file, and suggests nothing — the same dead end NeuRAG closed in 1.1.1 and
    this side never got, being the keep-in-sync twin of that db.py.

    A hint rather than an exception class: Neuron's store is loaded and saved
    through many call sites and `server.call_tool` already funnels every failure
    into text, so classifying at the boundary changes one place instead of
    thirty. Neuron's memory is rebuildable — that is the whole point of a
    decaying store — so the recovery really is this cheap, and saying so is
    worth more than the traceback alone.
    """
    text = f"{exc}".lower()
    if not any(m in text for m in _CORRUPT_MARKERS):
        return ""
    where = f" ({path})" if path else ""
    return (f"the graph store{where} is corrupt and could not be opened: {exc}. "
            f"Run `neuron doctor` for the details; if it cannot be repaired, "
            f"move the file aside and Neuron will start a new graph — the store "
            f"is a memory, not a source of truth.")


def _split_sql(script: str) -> list[str]:
    """Split a SQL script into executable statements.

    Comments are stripped BEFORE the split. The remote client has no
    ``executescript``, so the wrapper above cuts on ';' by hand — and a ';'
    inside a ``--`` comment truncates the statement that contains it, leaving
    the engine with "incomplete input" and the schema silently short a table.
    Neuron's own schemas carry no SQL comments today, so this never fired here;
    it fired in NeuRAG, whose db.py is the keep-in-sync port of this file, the
    first time someone commented a column. Fixed on both sides so the next
    person to copy between them copies the fix.

    ponytail: no string-literal awareness. Neither schema quotes a '--'; if one
    ever does, this needs a real tokenizer, not a bigger regex.
    """
    return [s.strip() for s in _re.sub(r"--[^\n]*", "", script).split(";") if s.strip()]


# Rolling backups of the local graph files. One snapshot per day, taken at the
# first open of the day (the state the previous day left behind), the newest
# BACKUP_KEEP kept; plus a tagged one before anything that archives nodes.
# 2026-09-12: a `consolidate` with drop_orphans archived 255 of 296 nodes, and
# the "recoverable" graveyard held keyword/salience/domain only — topics,
# episodes and links had to be carved out of freed SQLite pages. A copy from
# that morning would have been a `cp`.
BACKUP_KEEP = int(os.environ.get("NEURON_BACKUP_KEEP", "5") or 0)


def snapshot(path: str, tag: "str | None" = None, keep: int = BACKUP_KEEP) -> "str | None":
    """Consistent copy of a local graph file into ``<dir>/_backups/``.

    ``tag=None``: the daily one, ``<name>.<YYYY-MM-DD>.db`` — skipped if today's
    already exists, and the oldest are pruned down to ``keep``. A tag gives
    ``<name>.<tag>.db``, overwritten every time and never pruned (the
    pre-consolidate copy). Returns the backup path, or None when nothing was
    written (disabled, no file yet, remote tier, or already taken today).

    Copies through the sqlite3 backup API over a READ-ONLY connection: the
    result is one self-contained file with the WAL frames folded in, and the
    live WAL is left exactly where the worker put it (see connect_read_only).
    """
    if keep <= 0 or REMOTE_TURSO or not path or path == ":memory:":
        return None
    if not os.path.exists(path) or os.path.getsize(path) < SQLITE_MIN_VALID_SIZE:
        return None
    src_dir, name = os.path.split(path)
    base = name[:-3] if name.endswith(".db") else name
    # A graph created under a name with a colon lives in an NTFS stream; its
    # backup must still be a plain file (2026-12-03: it failed on every start).
    base = _re.sub(r'[<>:"|?*]', "_", base)
    bdir = os.path.join(src_dir, "_backups")
    stamp = tag or _time.strftime("%Y-%m-%d")
    dst = os.path.join(bdir, f"{base}.{stamp}.db")
    if tag is None and os.path.exists(dst):
        return None
    os.makedirs(bdir, exist_ok=True)
    src = connect_read_only(path)
    try:
        out = _sqlite3.connect(dst + ".tmp")
        try:
            src.backup(out)
            out.execute("PRAGMA journal_mode=DELETE")   # one self-contained file
        finally:
            out.close()
    finally:
        src.close()
    os.replace(dst + ".tmp", dst)
    if tag is None:
        daily = sorted(f for f in os.listdir(bdir)
                       if _re.fullmatch(_re.escape(base) + r"\.\d{4}-\d{2}-\d{2}\.db", f))
        for old in daily[:-keep] if keep else daily:
            try:
                os.remove(os.path.join(bdir, old))
            except OSError:
                pass
    return dst


def _ensure_parent_dir(path: str) -> None:
    """Make sure the file's parent directory exists before we open it.

    turso.connect() raises ``IoError: open: NotFound`` when the directory of the
    target file does not exist yet (unlike sqlite3.connect, which still needs the
    dir but fails with a different message). This bit brand-new contexts: the
    first save of a never-before-written context wrote graph_<ctx>.db into a dir
    that hadn't been created, so store_turn/auto crashed. Creating the parent dir
    here fixes it for BOTH engines. Skips special paths like ':memory:'.
    """
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass


# ponytail: permanent process-level cache, mirrors neurag/db.py
# _turso_conn_cache. pyturso 0.6.1 does not release its OS file lock on
# close() (confirmed in neurag/db.py), yet every call site here opens a
# fresh connection per operation (models.py alone: ~15 call sites) and
# closes it when done. Each of those "closes" leaks a native handle. Over
# a long-running process (daemon) or a large test run (271+ tests, many
# hitting the same context file repeatedly) that exhausted pyturso's
# native connection table — turso.connect() started failing everywhere in
# the process, including in unrelated packages (neurag) sharing the same
# pytest run. Caching by path and no-op'ing close() cuts total native
# opens from "one per operation" to "one per unique file". Upgrade path:
# drop this once pyturso actually releases handles on close().
# 2026-10-18, pyturso 0.8.3: WITHOUT the multi-process flags the lock still
# survives close(); WITH them (TURSO_OPEN_KW on Windows) another process
# opens the file after close(), and 2000 open/close in one process did not
# exhaust anything. Kept anyway: one connection per file is still cheaper.
_local_conn_cache: dict[str, object] = {}


class _LockedCursor:
    """Cursor whose native calls take the connection's lock: SELECT rows are
    stepped lazily inside fetch*(), so guarding execute() alone is not enough."""
    __slots__ = ("_cur", "_lock")

    def __init__(self, cur, lock):
        object.__setattr__(self, "_cur", cur)
        object.__setattr__(self, "_lock", lock)

    def fetchone(self):
        with self._lock:
            return self._cur.fetchone()

    def fetchall(self):
        with self._lock:
            return self._cur.fetchall()

    def fetchmany(self, *a, **k):
        with self._lock:
            return self._cur.fetchmany(*a, **k)

    def __iter__(self):
        while (row := self.fetchone()) is not None:
            yield row

    def __getattr__(self, name):        # description, rowcount, lastrowid...
        return getattr(object.__getattribute__(self, "_cur"), name)


class _CachedLocalConn:
    """Transparent proxy over a cached local Turso connection.

    ``close()`` only drops our reference — the real connection stays alive
    in ``_local_conn_cache`` for the next caller on the same path.

    Every native call takes one RLock. The cached connection is shared by every
    thread of the process, and pyturso 0.8.3 PANICS when two threads are inside
    it at once (wal.rs:3590) — a Rust panic kills the process; 0.6.1 raised a
    Python error. On 2026-10-18 parallel ingests killed the NeuRAG worker this
    way. keep-in-sync with NeuRAG/db.py _ThreadSafeConn.
    """
    __slots__ = ("_conn", "_lock")

    def __init__(self, conn):
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_lock", _threading.RLock())

    def execute(self, *a, **k):
        with self._lock:
            return _LockedCursor(self._conn.execute(*a, **k), self._lock)

    def executemany(self, *a, **k):
        with self._lock:
            return _LockedCursor(self._conn.executemany(*a, **k), self._lock)

    def commit(self):
        with self._lock:
            return self._conn.commit()

    def rollback(self):
        with self._lock:
            return self._conn.rollback()

    def close(self) -> None:
        pass  # cached connection stays open — see _open_local_engine

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_conn"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_conn"), name, value)


def _held_elsewhere(file: str) -> bool:
    """True if some handle has ``file`` open (Windows): an open that shares
    nothing is refused with a sharing violation while any other handle lives."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    GENERIC_READ, OPEN_EXISTING = 0x80000000, 3
    h = k32.CreateFileW(file, GENERIC_READ, 0, None, OPEN_EXISTING, 0, None)
    if h in (None, wintypes.HANDLE(-1).value):
        return True     # sharing violation, or cannot tell: either way, leave the file alone
    k32.CloseHandle(h)
    return False


def graphs_in_use(graphs_dir: str) -> list:
    """The graph files another process holds open (Windows; [] elsewhere).
    Offline scripts call it before writing: a running daemon keeps its graphs
    in memory and would write the moved rows back, and its lock refused the
    script's write only halfway through (2026-12-03 review)."""
    import glob
    if os.name != "nt":
        return []
    return [os.path.basename(f) for f in sorted(glob.glob(os.path.join(graphs_dir, "graph_*.db")))
            if _held_elsewhere(f)]


def refuse_while_in_use(graphs_dir: str) -> bool:
    """True (and says why on stderr) when a script must not write now."""
    held = graphs_in_use(graphs_dir)
    if held:
        import sys as _sys
        print(f"refused: {', '.join(held)} open in another process (the Gray Matter "
              f"daemon?). Stop it first: gray-matter stop", file=_sys.stderr)
    return bool(held)


def _set_aside_stale_tshm(path: str) -> bool:
    """Move a stale ``-tshm`` sidecar out of the way; True if one was moved.

    Live 2026-11-12..14: a ``-tshm`` left from an older run described WAL frames
    that the (empty) WAL no longer had, so every open failed with UnexpectedEof
    and Neuron wrote two days through the sqlite3 fallback. With the WAL empty or
    gone there is nothing the sidecar can describe, so it is stale by definition;
    with frames in the WAL it is left alone (they may be unreplayed writes).
    A sidecar some live process holds is never moved: Rust opens it with
    FILE_SHARE_DELETE, so a rename WOULD succeed (tried 2026-11-14) and the two
    processes would then coordinate on two different shared memories.
    Windows only: the multiprocess sidecar exists only with TURSO_OPEN_KW.
    """
    tshm, wal = path + "-tshm", path + "-wal"
    if os.name != "nt" or not os.path.exists(tshm) \
            or (os.path.exists(wal) and os.path.getsize(wal) > 0) or _held_elsewhere(tshm):
        return False
    try:
        os.replace(tshm, tshm + ".stale")
    except OSError:
        return False
    import sys as _sys
    print(f"neuron: '{os.path.basename(tshm)}' described WAL frames that do not exist — "
          f"set aside as .stale, reopening.", file=_sys.stderr)
    return True


def _open_local_engine(path: str):
    """Open the local pyturso engine, resilient to the L2 concurrent-open race.

    L2 (``store_turn -> open: NotFound``): when several daemons/workers hold the
    same ``graph_<ctx>.db`` and the worker clears+reloads the graph on every
    call, ``turso.connect()`` can transiently fail on the WAL/sidecar during a
    concurrent open. We ride it out with a couple of retries (re-ensuring the
    parent dir between tries), and if it STILL fails we degrade to ``sqlite3`` on
    the SAME file — the libSQL/sqlite on-disk format is compatible, so a
    ``store_turn`` falls back to the sqlite tier for that connection instead of
    crashing. Losing native vector-SQL for one call beats losing the write.
    """
    cached = _local_conn_cache.get(path)
    if cached is not None:
        try:
            cached._conn.execute("SELECT 1")
            DEGRADED_PATHS.discard(path)
            return cached
        except Exception:  # noqa: BLE001 — stale/dead cached connection
            _local_conn_cache.pop(path, None)

    last: Exception | None = None
    for attempt in range(3):
        try:
            conn = _CachedLocalConn(_local_turso.connect(path, **TURSO_OPEN_KW))
            conn.execute(f"PRAGMA busy_timeout={TURSO_BUSY_TIMEOUT_MS}")
            _local_conn_cache[path] = conn
            # Un-degrade: the sqlite3 fallback is never cached, so every
            # connect() already retries Turso. Only the FLAG was sticky, so
            # route() kept saying "degraded" long after the lock holder exited.
            DEGRADED_PATHS.discard(path)
            return conn
        except Exception as e:  # noqa: BLE001 — transient concurrent-open race
            last = e
            if "UnexpectedEof" in repr(e) and _set_aside_stale_tshm(path):
                continue
            _time.sleep(0.05 * (attempt + 1))
            _ensure_parent_dir(path)
    import sys as _sys
    # Say WHY. "open failed, degrading" covers two different worlds: a broken
    # file, and the ordinary case of a second process holding the same graph.
    # The engine takes an EXCLUSIVE lock and never releases it while the owner
    # lives, so the second opener is locked out by design, not by accident —
    # and the fallback is not free: sqlite3 cannot read a pending libSQL WAL,
    # so a degraded process can read stale state and write over it.
    DEGRADED_PATHS.add(path)
    if "Locking" in repr(last) or "os error 33" in repr(last):
        # Another process holds the graph. The old answer was a WRITABLE
        # sqlite3 on the same file — "losing vector SQL beats losing the
        # write". Measured 2026-09-12: it loses the OTHER process's writes,
        # because sqlite3 deletes the live WAL on close. Read-only here, and a
        # write in this process fails with the reason instead of silently
        # eating the first writer's turns.
        print(f"neuron: '{os.path.basename(path)}' is already open in another "
              f"process (exclusive lock) — this one is READ-ONLY. Use ONE writer "
              f"per graph: close the other client, or put Gray-Matter in front "
              f"as the single writer.", file=_sys.stderr)
        # A lock on a file that is not there (sidecar race): nothing to read,
        # nothing we may write — an empty read-only store says exactly that.
        ro = connect_read_only(path) if os.path.exists(path) else _sqlite3.connect(":memory:")
        return _ReadOnlyConn(ro, path)
    # Any other failure (the L2 NotFound race, a broken sidecar): nobody else
    # holds the file, so a writable sqlite3 on it is the single opener. It
    # reads the libSQL WAL too (checked 2026-12-03: 87 facts held only in a
    # graph's WAL, read by plain sqlite3), so one opener loses nothing.
    print(f"neuron: local Turso open failed ({last!r}) after retries — degrading "
          f"to sqlite3 for this connection (L2 guard).", file=_sys.stderr)
    return _sqlite3.connect(path)


def connect(path: str):
    """Open a connection to the main graph store, preferring real Turso cloud."""
    if REMOTE_TURSO:
        return RemoteTursoConnection(TURSO_DATABASE_URL, TURSO_AUTH_TOKEN)
    _ensure_parent_dir(path)
    if LOCAL_TURSO_ENGINE:
        return _open_local_engine(path)
    return _sqlite3.connect(path)


def connect_local(path: str):
    """Connect to a specific local file via the local Turso engine (or sqlite3).

    Use this for code that must address a particular seed/graph file by path
    (e.g. per-context vector search) — those operations are inherently
    file-scoped and stay local even when a remote Turso cloud database is
    configured for the main graph store via ``connect()``.
    """
    _ensure_parent_dir(path)
    if LOCAL_TURSO_ENGINE:
        return _open_local_engine(path)
    return _sqlite3.connect(path)
