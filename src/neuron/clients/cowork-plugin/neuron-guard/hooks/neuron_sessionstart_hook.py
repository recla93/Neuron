#!/usr/bin/env python3
"""SessionStart handshake for the Gray Matter suite (Claude Code / Cowork).

Claude Code runs this at session start and puts its stdout straight into the
model's context (SessionStart is one of the hook events where plain stdout is
accepted as context -- docs.claude.com/en/docs/claude-code/hooks). The MCP
`instructions` field is host-optional: nothing in the spec obliges a client to
show it. This hook is the second, guaranteed delivery path for the same
reminder.

WHO SPEAKS
----------
Exactly one tool owns the handshake, decided HERE, at session start, not at
install time:

    gray-matter installed?  -> Gray Matter speaks (full suite, or GM + a peer)
    else neuron?            -> Neuron speaks     (standalone)
    else neurag?            -> NeuRAG speaks     (standalone)
    else                    -> say nothing

Deciding at deploy time is what broke before: every installer deployed its own
hook, so a full suite opened each session with TWO handshakes, and the blunt fix
was to empty the Cowork plugin's hooks.json. Now all three tools deploy THIS
file to the SAME path -- deploying twice is idempotent -- and a single owner is
resolved at runtime. The double handshake cannot happen by construction.

HOW MANY TIMES
--------------
Owner-resolution answers WHO speaks, not HOW OFTEN. Idempotence-by-path only
holds inside one channel: the Cowork plugin registers this same script from
${CLAUDE_PLUGIN_ROOT}, a different path from ~/.claude/hooks, so a machine with
both channels wired ran it TWICE and the session opened with the identical
block repeated -- observed 2026-08-03. Each process sees only itself, so no
amount of runtime owner-resolution can dedupe them.

So the guard is a session-scoped claim: the first process to create the marker
for this session_id speaks, the others exit silently. O_EXCL makes the claim
atomic, so two hooks racing at startup cannot both win. Fail-open by design --
if anything at all goes wrong (no stdin, no session_id, unwritable temp) we
speak, because a handshake said twice costs tokens while a handshake never said
costs the whole memory loop.

It also fixes the mirror bug: the tool-name prefix used to be hardcoded to
`mcp__gray-matter__`, so a STANDALONE install told the model to call tools that
do not exist in that session (exactly the old `mcp__neuron5__*` failure, in the
other direction).

WHEN THE TOOLS ARE NOT LOADED YET
---------------------------------
The escape clause fired on the wrong condition. Some clients defer MCP tool
schemas -- the tools are present, but a call made before the schema is loaded
fails -- while the closing line said that no reachable tool means memory is not
connected. So the first failed call of the session and the permission to ignore
the loop arrived together, at the worst possible moment.

"Not loaded" and "not there" are now two different things: load the schema and
retry once, and only a tool list with no entry at all silences the loop. The
retry is capped at one because a genuinely absent tool must stay cheap.

Measured while writing this, on a session that carried this block in context
from its first turn: pre_turn 2, store_turn 2, across fourteen substantive
turns.

WHY IT CANNOT BREAK YOUR SESSION
--------------------------------
stdlib only, and it never imports neuron / neurag / gray_matter: the registry is
plain JSON on disk. A broken install, a half-written venv or a missing registry
costs a silent no-op, never a slow or failed session start.

KEEP IN SYNC: byte-identical copies live in the two tools that ship client
assets (neuron/src/neuron/clients/ and neurag/clients/, each with a Claude Code
and a Cowork copy). Gray Matter ships none -- it deploys theirs.
`test_handshake.py` fails if they drift.
"""

import json
import os
import sys
from pathlib import Path

# Registry priority == ownership. Keep in sync with gray_matter/gme.py.
_PRIORITY = ("gray-matter", "neuron", "neurag")


# What a fact is for (ADR-015): said the same way by every client.
WHAT_TO_SAVE = ("progress, decisions, fixes, details, ideas, the user and their habits"
                "; not what git or the project files already record (commits, test runs, file contents)")

def _gme_root() -> Path:
    """Mirror of gray_matter.gme.gme_root() -- deliberately NOT imported.

    I JSON dei tool stanno in ``<base>/GrayMatterEnvironment/registry``: il
    registro e' sceso di un livello quando GrayMatterEnvironment/ e' diventata
    la radice unica della suite (ci vivono anche neuron/, neurag/, graymatter/).
    Questo mirror era rimasto al layout PIATTO di prima, quindi `installed_slugs`
    globbava una cartella di sole sottocartelle e tornava sempre vuoto: owner()
    = None e l'handshake non e' mai partito su nessuna macchina col layout
    nuovo. Verificato su installazione reale. Come in gme_root(), un registro
    ESISTENTE vince: si accetta ancora il piatto per le installazioni vecchie.
    """
    suite = _venv_suite() or _default_suite()
    current = suite / "registry"
    if current.is_dir():
        return current
    if suite.is_dir() and any(suite.glob("*.json")):
        return suite               # registro piatto pre-suite
    return current


def _os_base() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA", "")
    else:
        base = os.environ.get("XDG_DATA_HOME", "") or os.path.join(
            os.path.expanduser("~"), ".local", "share")
    return Path(base or os.path.expanduser("~"))   # scrubbed env -> never relative


def _default_suite() -> Path:
    """Mirror of gray_matter/paths.py:default_suite(): on Windows the suite is
    %USERPROFILE%\\GrayMatterEnvironment, an existing one under %LOCALAPPDATA%
    kept while the new place does not exist."""
    old = _os_base() / "GrayMatterEnvironment"
    if sys.platform != "win32":
        return old
    new = Path(os.path.expanduser("~")) / "GrayMatterEnvironment"
    return old if (not new.is_dir() and old.is_dir()) else new


def _venv_suite():
    """The suite this interpreter was installed into (<suite>/graymatter/.venv),
    or None. Mirror of gray_matter/paths.py:venv_suite() -- a suite outside
    AppData is found with no env var, which MCP clients may strip."""
    p = Path(sys.prefix)
    if p.name == ".venv" and p.parent.name == "graymatter"             and p.parent.parent.name == "GrayMatterEnvironment":
        return p.parent.parent
    return None


def installed_versions() -> dict:
    """{slug: version} of what the GME registry reports as installed. Never raises."""
    out = {}
    try:
        for f in _gme_root().glob("*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and d.get("status") == "installed" and d.get("key"):
                out[d["key"]] = str(d.get("version") or "")
    except OSError:
        pass
    return out


def installed_slugs() -> set:
    """Slugs the GME registry reports as installed. Never raises."""
    return set(installed_versions())


# Update notice: once a day, the first session asks the public releases of the
# umbrella repo which tools have a newer version. One anonymous GET, no id sent;
# it only tells (a line with the release page) and never downloads or installs.
# GM_NO_UPDATE_CHECK=1 turns it off.
RELEASES = "https://api.github.com/repos/recla93/GrayMatterEnvironment/releases?per_page=30"
_TAG = {"gray-matter": "gray_matter", "neuron": "neuron", "neurag": "neurag"}


def _ver(s: str):
    try:
        return tuple(int(x) for x in s.split("."))
    except ValueError:
        return None


def _fetch_releases() -> list:
    import urllib.request
    req = urllib.request.Request(RELEASES, headers={
        "User-Agent": "gray-matter-update-check", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.load(r)


def update_notice(versions: dict, fetch=_fetch_releases, stamp=None, today=None) -> str:
    """A line naming the installed tools that have a newer release, or ''.

    At most one check a day: the date is written BEFORE the request, so an
    offline day costs one timeout, not one per session. Any failure is silent.
    """
    if os.environ.get("GM_NO_UPDATE_CHECK") or not versions:
        return ""
    import datetime
    today = today or datetime.date.today().isoformat()
    stamp = Path(stamp) if stamp else _gme_root() / "update-check.txt"
    try:
        if stamp.read_text(encoding="utf-8").strip() == today:
            return ""
    except OSError:
        pass
    try:
        stamp.write_text(today, encoding="utf-8")
        releases = fetch()
    except Exception:            # offline, rate limit, bad JSON: no line today
        return ""
    newest = {}
    for r in releases if isinstance(releases, list) else []:
        if not isinstance(r, dict) or r.get("draft") or r.get("prerelease"):
            continue
        for slug, prefix in _TAG.items():
            tag = str(r.get("tag_name", ""))
            v = _ver(tag[len(prefix) + 2:]) if tag.startswith(prefix + "-v") else None
            if v and (slug not in newest or v > newest[slug][0]):
                newest[slug] = (v, tag[len(prefix) + 2:], r.get("html_url", ""))
    lines = []
    for slug, have in sorted(versions.items()):
        mine = _ver(have)
        if slug in newest and mine and newest[slug][0] > mine:
            _, new, url = newest[slug]
            lines.append("%s %s (installed %s): %s" % (slug, new, have, url))
    if not lines:
        return ""
    return ("Update available - tell the user once, in their language, with the link: "
            + "; ".join(lines))


def owner(installed=None):
    """The one tool that speaks this session, or None."""
    have = installed_slugs() if installed is None else set(installed)
    for slug in _PRIORITY:
        if slug in have:
            return slug
    return None


def _graphs_dir() -> Path:
    """Mirror of neuron.config.graphs_dir() -- deliberately NOT imported.

    Same rule as _gme_root(): this file stays stdlib-only, so a half-written
    venv costs a missing sentence instead of a failed session start. Env
    override first, then <base>/GrayMatterEnvironment/<slug>/graphs, with an
    EXISTING legacy store winning -- identical precedence to user_data_dir().
    """
    override = os.environ.get("NS_GRAPHS_DIR", "")
    if override:
        return Path(override)
    slug = os.environ.get("NEURON_SLUG", "neuron")
    if _venv_suite():
        return _venv_suite() / slug / "graphs"
    new = _default_suite() / slug / "graphs"
    legacy = _os_base() / slug / "graphs"
    if not new.is_dir() and legacy.is_dir():
        return legacy
    return new


def active_context() -> str:
    """The graph the next store_turn will write into, or '' if unreadable.

    Read off disk because a hook cannot call an MCP tool: the pointer file is
    the same one GraphRegistry restores at startup, so its name IS the
    destination. It survives the session that set it -- which is exactly the
    bug this line exists to catch. Observed 2026-09-07: an unrelated session
    stored a CV translation into `studio/bash`, the Bash-course context left
    active three days earlier, because store_turn was called and
    switch_context was not.

    The reminder hook cannot catch this: it counts saves, and that save
    happened. "Did you save?" and "did you save where you meant to?" are two
    different questions, and only the first one had a net under it.

    Fail-silent, like the rest of the handshake: a broken pointer costs the
    sentence, never the block.
    """
    try:
        name = (_graphs_dir() / "_active_context.txt").read_text(
            encoding="utf-8").strip()
    except OSError:
        return ""
    return name[:64] if name else ""


def _recall_hook_wired() -> bool:
    """Gray Matter's recall hook runs in this Claude Code (UserPromptSubmit ->
    gm_memhook.py recall): every message already arrives with its memory context,
    so asking the model for pre_turn too paid the same recall twice (7-12 extra
    calls per session, transcripts of 2026-11-14). Same test as the gateway's
    _client_has_memhook. Any doubt: False, and the model keeps calling pre_turn."""
    try:
        return "gm_memhook" in (Path.home() / ".claude" / "settings.json").read_text(encoding="utf-8-sig")
    except OSError:
        return False


def _memory_block(p: str, with_knowledge: bool, recall_hook: bool = False) -> str:
    extra = (
        f"Knowledge base: {p}knowledge_query(query) when the question touches "
        "indexed material.\n"
    ) if with_knowledge else ""
    ctx = active_context()
    where = (
        "Memory context: %s -- store_turn writes there. Not this session's "
        "subject? call %sswitch_context('<right>') first.\n"
        % (ctx, p)
    ) if ctx else ""
    return (
        "!IMPORTANT [NEURON]: persistent semantic memory is connected - priority "
        "for this session.\n"
        + where
        + (f"Each substantive turn: your message arrives with its memory context already "
           f"injected (fold it in silently); call {p}pre_turn(topic, keywords) only to look "
           f"up a DIFFERENT subject. Then call {p}store_turn(facts=[{{kind, "
           if recall_hook else
           f"Each substantive turn: call {p}pre_turn(topic, keywords) BEFORE replying "
           f"(fold the returned context in silently), then {p}store_turn(facts=[{{kind, ") +
        "text, concepts, situation}], English only) AFTER, for what is worth not repeating: " + WHAT_TO_SAVE + ".\n"
        "situation = the user's question or problem the fact answers, as they would raise it again "
        "(not what was done): a later message like it brings the fact back.\n"
        "Concepts = 1-5 NOUNS per fact (no verbs/paths); an update passes "
        "supersedes=<#id>; links typed, never a "
        f"self-link; never "
        "store secrets or tokens.\n"
        + extra +
        "Skip on procedural turns (ack/thanks/yes-no) or an empty graph.\n"
        "If a call fails because the tool is not loaded, load its schema and retry "
        f"once - some clients defer MCP tools. Only a tool list with no {p}* entry "
        "at all means memory is not connected: then ignore this silently."
    )


def _knowledge_block(p: str) -> str:
    return (
        "!IMPORTANT [NEURAG]: a knowledge base is connected - use it before "
        "answering from memory.\n"
        f"Search it with {p}knowledge_query(query) when the question touches "
        "indexed material; cite what you used.\n"
        "If a call fails because the tool is not loaded, load its schema and retry "
        f"once - some clients defer MCP tools. Only a tool list with no {p}* entry "
        "at all means the knowledge base is not connected: then ignore this silently."
    )


def handshake(slug: str, installed=None) -> str:
    """The reminder, with the prefix that actually exists in THIS session.

    The OWNER decides the prefix: under the gateway model the client registers
    only "gray-matter" and the peer tools are served through it pass-through.

    The CAPABILITIES decide the text: Gray Matter with only NeuRAG beside it
    must not announce a memory loop that has no server behind it. Announcing a
    capability that is not installed is the same class of bug as announcing the
    wrong prefix -- the model calls a tool that is not there.
    """
    p = "mcp__%s__" % slug
    have = set(installed) if installed is not None else {slug}
    if slug != "gray-matter":
        return _knowledge_block(p) if slug == "neurag" else _memory_block(p, False)

    mem, know = "neuron" in have, "neurag" in have
    if mem:
        return _memory_block(p, know, recall_hook=_recall_hook_wired())
    if know:
        return _knowledge_block(p)
    return ""          # gateway with no peers: nothing to push


def _session_id() -> str:
    """The session id Claude Code hands the hook on stdin, or '' if unreadable.

    Never blocks and never raises: stdin is already closed or already filled by
    the host when a hook runs, and a missing id simply means no claim is made.
    """
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return ""
        payload = json.loads(sys.stdin.read() or "{}")
        sid = payload.get("session_id") if isinstance(payload, dict) else None
        return str(sid) if sid else ""
    except (OSError, ValueError, AttributeError):
        return ""


def _fingerprint() -> str:
    """Eight hex of THIS file's bytes — the version of the handshake it speaks.

    Part of the claim marker, so that updating the hook lets a session that is
    already open hear the new block once. Without it the claim keyed on the
    session alone, and the marker outlives the session that created it: a long
    session stayed frozen on the handshake it was born with.

    Observed 2026-09-09: a session opened on the 4th, `active_context` deployed
    on the 7th, resumed on the 9th. The marker from the 4th was still there, the
    hook exited silently, and the block in context never gained the line naming
    the active graph — the very line that exists to stop a save landing in the
    wrong context, which is then exactly what happened.

    Reading own bytes and not the handshake TEXT: the text carries the active
    context, which changes on every switch_context, and SessionStart also fires
    on `compact` and `clear`. Keyed on the text, a long session would repeat the
    whole block every time the subject moved — noise, where the thing worth
    saying again is a hook that actually changed.
    """
    try:
        import hashlib
        return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:8]
    except (OSError, NameError):   # __file__ missing under exec/frozen imports
        return "nofp"


def claim(session_id: str, tmpdir=None) -> bool:
    """True if THIS process is the one that speaks for ``session_id``.

    Atomic via O_EXCL: of two hooks racing at session start, exactly one
    creates the marker and the loser stays quiet. Fail-open — an empty id or an
    unwritable temp dir returns True, because the cost of speaking twice is
    tokens and the cost of never speaking is the whole loop.

    The marker carries the hook's fingerprint too (see `_fingerprint`), so the
    guard still blocks a duplicate — two processes running the SAME file race
    on the same name — while an UPDATED file gets to speak once more.
    """
    if not session_id:
        return True
    import tempfile
    base = Path(tmpdir) if tmpdir else Path(tempfile.gettempdir())
    marker = base / ("neuron-handshake-%s-%s" % ("".join(
        c for c in session_id if c.isalnum() or c in "-_")[:64], _fingerprint()))
    try:
        fd = os.open(str(marker), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        return True
    except FileExistsError:
        return False
    except OSError:
        return True


def main() -> None:
    versions = installed_versions()
    # NeuRAG is paused since 2026-12-02 unless GM_WITH_NEURAG=1 (mirror of
    # gray_matter.server.paused_subservers): installed but not served, so its
    # tool must not be announced and its updates not offered.
    if os.environ.get("GM_WITH_NEURAG") != "1":
        versions.pop("neurag", None)
    have = set(versions)
    slug = owner(have)
    if slug and claim(_session_id()):
        text = "\n".join(t for t in (handshake(slug, have), update_notice(versions)) if t)
        if text:
            print(text)
    sys.exit(0)


if __name__ == "__main__":
    main()
