"""SELF, phase 1 (work/design/SELF-2026-12-09.md ch. 10): the model's own graph.

One Neuron context per model version, `self/<model>`. No new fact kinds: a fact
there is a portrait (concept `portrait`, at most PORTRAIT_MAX chars, a new one
supersedes the old: that is the versioning) or an episode (concept `episode`:
situation -> what I did -> what was right). Each one says where it came from with
a concept `origin:own|asked|invited`.

Switched on by a file `self.flag` in Neuron's graphs folder: empty = every
model, else one model id per line. Stdlib only: the server wires it in.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta

PREFIX = "self/"
FLAG = "self.flag"
PORTRAIT, EPISODE = "portrait", "episode"
PORTRAIT_MAX = 600
ORIGINS = ("own", "asked", "invited")
MIRROR_DAYS = 7
_MODEL = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


def is_self(ctx: str) -> bool:
    return str(ctx or "").startswith(PREFIX)


def context_for(model: str, graphs_dir: str) -> str:
    """`self/<model>` when SELF is on for `model`, else ""."""
    model = str(model or "").strip().lower()
    if not _MODEL.fullmatch(model):
        return ""
    try:
        with open(os.path.join(graphs_dir, FLAG), encoding="utf-8") as fh:
            allowed = [ln.strip().lower() for ln in fh if ln.strip() and not ln.startswith("#")]
    except OSError:
        return ""
    return PREFIX + model if not allowed or model in allowed else ""


def flag_exists(graphs_dir: str) -> bool:
    return os.path.exists(os.path.join(graphs_dir, FLAG))


def _active(g, concept: str) -> list:
    return sorted((f for f in g.facts.values()
                   if f["status"] == "active" and concept in f["concepts"]),
                  key=lambda f: f["created_at"])


def portrait(g) -> "dict | None":
    found = _active(g, PORTRAIT)
    return found[-1] if found else None


def episode_line(f: dict) -> str:
    """`[episode] <situation → what I did → right: what was right> #id`: the
    action hook keeps a line that names its command."""
    return f"[episode] {f['text']} #{f['id']}"


# Phase 2: which facts each model wrote. A fact records its client, not its
# model, so SELF keeps its own ledger beside the graphs: one JSON line per
# store_turn made with SELF on (the ids saved, the pendings it closed on its
# own). No schema change; the mirror filters on it.
LEDGER = "self_facts.jsonl"
_SAVED = re.compile(r"facts: \d+ saved — ([^\n]*)")
_IDS = re.compile(r"#([0-9a-f]{8}) \w+")
_AUTO = re.compile(r"closes pending #([0-9a-f]{8}) \(automatically\)")


def record(folder: str, ctx: str, report: str) -> None:
    m = _SAVED.search(report or "")
    if not (folder and ctx and m):
        return
    row = {"day": date.today().isoformat(), "self": ctx,
           "facts": _IDS.findall(m.group(1)), "auto_closed": _AUTO.findall(report)}
    try:
        with open(os.path.join(folder, LEDGER), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass                          # the mirror loses one turn, never the store


def ledger(folder: str, ctx: str) -> "tuple[set, set]":
    """(fact ids this model wrote, pendings auto-closed by its facts)."""
    ids, auto = set(), set()
    try:
        with open(os.path.join(folder, LEDGER), encoding="utf-8") as fh:
            for ln in fh:
                try:
                    row = json.loads(ln)
                except ValueError:
                    continue
                if row.get("self") == ctx:
                    ids.update(row.get("facts") or [])
                    auto.update(row.get("auto_closed") or [])
    except OSError:
        pass
    return ids, auto


def _words(text: str) -> set:
    return set(re.findall(r"[a-z0-9]{3,}", str(text or "").lower()))


REOPEN_OVERLAP = 0.6    # word overlap (Jaccard) for "the same pending, stored again"


def reopened(pending_g, auto_closed: set) -> str:
    """Pendings closed automatically by this model's facts that came back: a
    later pending with mostly the same words (the closure note says 'if it is
    not done, store it again'). A premature closure."""
    if pending_g is None or not auto_closed:
        return ""
    closed = [pending_g.facts[i] for i in auto_closed if i in pending_g.facts]
    later = [f for f in pending_g.facts.values() if f["kind"] == "pending"]
    back = 0
    for c in closed:
        w = _words(c["text"])
        back += any(f["created_at"] > c["created_at"] and f["id"] != c["id"] and w
                    and len(w & _words(f["text"])) / len(w | _words(f["text"])) >= REOPEN_OVERLAP
                    for f in later)
    return f"pendings: {back} of {len(closed)} closed automatically by your facts came back" if closed else ""


def mirror(g, days: int = MIRROR_DAYS, ids: "set | None" = None) -> str:
    """The minimal mirror (R2): progress facts followed within `days` by a fix
    sharing at least two of their concepts. Per concept, top 3.
    Live graymatter 11/12: one shared concept matched 272 of 420 (hubs like
    'release', 'gate'), two matched 33 (8%); of 5 sampled pairs 1-2 were a 'done'
    later proved wrong, the rest follow-up work: a signal, not a verdict.
    `ids`: only the progress facts this model wrote (the ledger); None = all."""
    def when(f):
        return datetime.fromisoformat(f["created_at"][:19])
    prog = [f for f in g.facts.values() if f["kind"] == "progress" and "handoff" not in f["concepts"]
            and (ids is None or f["id"] in ids)]
    fixes = [f for f in g.facts.values() if f["kind"] == "fix"]
    hit, themes = 0, {}
    for p in prog:
        t0 = when(p)
        shared = next((set(p["concepts"]) & set(x["concepts"]) for x in fixes
                       if t0 < when(x) <= t0 + timedelta(days=days)
                       and len(set(p["concepts"]) & set(x["concepts"])) >= 2), None)
        if shared:
            hit += 1
            for c in shared:
                themes[c] = themes.get(c, 0) + 1
    if not prog:
        return ""
    top = ", ".join(f"{c} {n}" for c, n in sorted(themes.items(), key=lambda kv: -kv[1])[:3])
    return (f"mirror: {hit} of {len(prog)} progress facts here were followed within {days} days "
            f"by a fix on two of their concepts (a signal: some are follow-up work)"
            + (f" ({top})" if top else ""))


# One invitation of each type per model per day (W4: few episodes, strong ones),
# kept in INVITED_FILE beside the graphs: in memory only, a daemon restart (every
# live install) invited again the same day. No folder: memory only (tests).
INVITED_FILE = "self_invited.json"
_INVITED: dict = {}


def _once(ctx: str, kind: str, folder: str = "") -> bool:
    key, today = f"{ctx}|{kind}", date.today().isoformat()
    path = os.path.join(folder, INVITED_FILE) if folder else ""
    seen = _INVITED
    if path:
        try:
            with open(path, encoding="utf-8") as fh:
                seen = json.load(fh)
        except (OSError, ValueError):
            seen = {}
    if seen.get(key) == today:
        return False
    seen[key] = today
    if path:
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(seen, fh)
            os.replace(path + ".tmp", path)
        except OSError:
            pass                      # a lost mark costs one extra invitation, never a store
    return True


def _q(text: str, cap: int = 220) -> str:
    """A fact's text as a quoted argument of the draft call: one line, no quote
    that would close it, cut at a word."""
    t = " ".join(str(text or "").split()).replace("'", "’")
    return t if len(t) <= cap else t[:cap].rsplit(" ", 1)[0] + "…"


def draft(old: "dict | None", new_text: str) -> str:
    """The episode the daemon composes on a correction (design ch. 9.3, point 4):
    what was expected (the corrected fact), what was right (the correction).
    The model accepts it, rewrites it or ignores it."""
    if not old:
        return ""
    sit = old.get("situation") or ", ".join(c for c in old.get("concepts", []) if c != "handoff")
    return (f"Draft: self_note(kind='episode', origin='invited', situation='{_q(sit, 120)}', "
            f"text='expected: {_q(old.get('text'))}', right='{_q(new_text)}')")


def invitation(ctx: str, arguments: dict, report: str, g, self_g,
               folder: str = "", lookup=None, mirror_text=None) -> str:
    """At most one line, appended to a store_turn answer, in the three moments
    that already exist: a handoff (rewrite the portrait), a correction (an
    episode, drafted when `lookup(fid)` finds the corrected fact), a pending
    closed (a take-away)."""
    facts = [f for f in arguments.get("facts") or [] if isinstance(f, dict)]
    if str(arguments.get("handoff") or "").strip() and _once(ctx, PORTRAIT, folder):
        cur = portrait(self_g)
        mir = mirror_text() if callable(mirror_text) else mirror(g)
        return ("[self] End of a block. Rewrite your portrait? "
                + (f"Current: #{cur['id']} (pre_turn(topic='#{cur['id']}')). " if cur else "None yet. ")
                + (f"{mir}. " if mir else "")
                + f"self_note(kind='portrait', text=<= {PORTRAIT_MAX} chars: first line the imprint "
                  "(how I answer · what drives me), then how I work · where I go wrong · what I do not "
                  "know, each citing its episodes>, origin='invited'). Not now? Ignore this line.")
    fixed = next((f for f in facts if (f.get("kind") == "fix" and f.get("supersedes"))
                  or (isinstance(f.get("link"), dict)
                      and f["link"].get("type") in ("disputes", "failed_for"))), None)
    if fixed is not None and _once(ctx, EPISODE, folder):
        old = str(fixed.get("supersedes") or fixed["link"].get("to") or "").lstrip("#")
        d = draft(lookup(old) if lookup else None, fixed.get("text", ""))
        return (f"[self] You corrected #{old}. An episode? "
                + (f"{d}. Keep it, rewrite it, or ignore this line." if d else
                   "self_note(kind='episode', situation=<when it happens>, text=<what I did>, "
                   "right=<what was right>, origin='invited'). Not worth it? Ignore this line."))
    closed = re.search(r"closes pending #([0-9a-f]{8})", report)
    if closed and _once(ctx, "pending", folder):
        return (f"[self] Pending #{closed.group(1)} closed. A take-away on how you work? "
                "self_note(kind='episode', ..., origin='invited'). Nothing? Ignore this line.")
    return ""


def note_parts(arguments: dict) -> "tuple[str, list, str, str]":
    """(text, concepts, situation, error) of a self_note call."""
    kind = str(arguments.get("kind") or "").strip().lower()
    origin = str(arguments.get("origin") or "own").strip().lower()
    text = " ".join(str(arguments.get("text") or "").split())
    sit = " ".join(str(arguments.get("situation") or "").split())
    if kind not in (PORTRAIT, EPISODE):
        return "", [], "", "kind must be 'portrait' or 'episode'"
    if origin not in ORIGINS:
        return "", [], "", f"origin must be one of {', '.join(ORIGINS)}"
    if not text:
        return "", [], "", "text is empty"
    extra = [str(c) for c in arguments.get("concepts") or [] if str(c).strip()][:3]
    if kind == PORTRAIT:
        if len(text) > PORTRAIT_MAX:
            return "", [], "", f"a portrait is at most {PORTRAIT_MAX} chars ({len(text)} given): choose"
        return text, [PORTRAIT, f"origin:{origin}"], "Who am I in this work? How do I answer?", ""
    right = " ".join(str(arguments.get("right") or "").split())
    if not (sit and right):
        return "", [], "", "an episode needs situation, text (what I did) and right (what was right)"
    # The situation goes IN the text: a fact is embedded as concepts + text, not
    # its situation field. Live 11/12, 'git commit' against the first episode:
    # 0.547 without it (under SELF_EPISODE_SIM 0.55), 0.887 raw with it.
    return f"{sit} → {text} → right: {right}", [EPISODE, f"origin:{origin}", *extra], sit, ""


if __name__ == "__main__":   # self-check: python -I selfmode.py
    import tempfile

    class G:
        def __init__(self, facts):
            self.facts = {f["id"]: f for f in facts}

    def fact(i, kind, concepts, day, status="active"):
        return {"id": i, "kind": kind, "concepts": concepts, "status": status,
                "created_at": f"2026-12-{day:02d}T10:00:00", "text": i}

    d = tempfile.mkdtemp()
    assert context_for("claude-opus-5-5", d) == ""                       # no flag: off
    open(os.path.join(d, FLAG), "w").close()
    assert context_for("claude-opus-5-5", d) == "self/claude-opus-5-5"   # empty flag: every model
    assert context_for("../x", d) == "" and context_for("", d) == ""
    with open(os.path.join(d, FLAG), "w") as fh:
        fh.write("claude-fable-5-2\n")
    assert context_for("claude-opus-5-5", d) == ""                       # not in the list
    g = G([fact("p1", "progress", ["hook", "recall"], 1), fact("f1", "fix", ["hook", "recall"], 3),
           fact("p2", "progress", ["gui", "mode"], 1), fact("f2", "fix", ["gui", "mode"], 20),
           fact("p3", "progress", ["gate"], 1), fact("f3", "fix", ["gate", "smoke"], 2)])
    assert mirror(g).startswith("mirror: 1 of 3"), mirror(g)     # p2: too late; p3: one concept
    assert "hook 1" in mirror(g)
    sg = G([fact("a", "fact", [PORTRAIT], 1, "superseded"), fact("b", "fact", [PORTRAIT], 2)])
    assert portrait(sg)["id"] == "b"
    assert invitation("self/m", {"handoff": "x"}, "", g, sg).startswith("[self] End of a block")
    assert invitation("self/m", {"handoff": "x"}, "", g, sg) == ""        # once a day
    assert "corrected #p1" in invitation("self/m", {"facts": [{"kind": "fix", "supersedes": "p1"}]}, "", g, sg)
    assert "Pending #0123abcd" in invitation("self/m", {}, "#x fix, closes pending #0123abcd", g, sg)
    old = {"id": "p1", "text": "it's done", "concepts": ["hook", "recall"], "situation": ""}
    _INVITED.clear()
    line = invitation("self/m", {"facts": [{"kind": "fix", "supersedes": "p1", "text": "it was not"}]},
                      "", g, sg, lookup={"p1": old}.get)
    assert "situation='hook, recall'" in line and "text='expected: it’s done'" in line \
        and "right='it was not'" in line, line
    f2 = tempfile.mkdtemp()
    assert _once("self/m", "x", f2) and not _once("self/m", "x", f2)
    _INVITED.clear()
    assert not _once("self/m", "x", f2), "the mark survives a restart"
    led = tempfile.mkdtemp()
    record(led, "self/m", "facts: 2 saved — #p1 progress, #aaaaaaaa fix, closes pending #bbbbbbbb (automatically)")
    record(led, "self/m", "facts: 1 saved — #0000000a progress")
    record(led, "self/x", "facts: 1 saved — #11111111 progress")
    ids, auto = ledger(led, "self/m")
    assert ids == {"aaaaaaaa", "0000000a"} and auto == {"bbbbbbbb"}, (ids, auto)   # "p1" is no id
    assert mirror(g, ids={"zzz"}) == "" and mirror(g, ids={"p1"}).startswith("mirror: 1 of 1")
    pg = G([{**fact("bbbbbbbb", "pending", [], 1), "text": "fix the export of empty contexts"},
            {**fact("cccccccc", "pending", [], 3), "text": "fix the export of the empty contexts again"}])
    assert reopened(pg, auto) == "pendings: 1 of 1 closed automatically by your facts came back"
    assert note_parts({"kind": "episode", "text": "a", "situation": "s"})[3]   # no `right`
    assert note_parts({"kind": "portrait", "text": "x" * 601})[3]
    t, c, s, e = note_parts({"kind": "episode", "text": "a", "right": "b", "situation": "s", "origin": "asked"})
    assert not e and c[:2] == [EPISODE, "origin:asked"] and t == "s → a → right: b"
    print("selfmode ok")
