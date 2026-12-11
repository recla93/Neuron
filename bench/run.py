"""Recall benchmark for Neuron: ADR-015, fase 0.

A fixed memory (recall.json `facts`) is written through the public tool path,
then each real message is asked through the path the hook uses, and the answer
is checked for the facts it should bring. Before this, every recall threshold
was tuned on two or three samples kept in a session, and one of those
measurements turned out wrong an hour later.

    python neuron/bench/run.py               # both read modes, table
    python neuron/bench/run.py --json        # same, machine-readable
    python neuron/bench/run.py --mode extract -v   # one mode, every answer

Read modes (gray_matter/server.py `_hook_recall`):
  extract  committed b29a186: neuron extract(message) -> pre_turn(topic, keywords)
  message  uncommitted on 2026-11-08: pre_turn(topic=message), no keywords

What it reports, per mode:
  stored    facts still in the graph after the writes (the write side loses
            some today: per-node cap, merges)
  recall    expected facts found / expected facts, over all messages
  full      messages with every expected fact
  noise     facts shown that the message did not expect, per message
  off_topic facts shown on the off-topic messages (should be 0)
  quiet     procedures shown on real messages that need none (sets with `quiet`)
  chars     answer length per message: what each recall costs in context

Runs on the real embedder, in a throwaway graph directory: never touches the
user's memory. One process, the same rule as the suites.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import sys
import tempfile

_HERE = pathlib.Path(__file__).resolve().parent
SET = _HERE / "recall.json"
SIG = 40          # a fact is "shown" when its first SIG characters are in the answer
MODES = ("extract", "message")

if __name__ == "__main__" and os.environ.get("PYTHONHASHSEED") != "0":
    # Ties in the ranking follow set order, i.e. str hashing: two identical runs
    # differed by a found fact. A fixed seed makes a number comparable to the last.
    import subprocess
    sys.exit(subprocess.call([sys.executable, *sys.argv], env={**os.environ, "PYTHONHASHSEED": "0"}))

_TMP = tempfile.mkdtemp(prefix="neuron-bench-")
# Before importing neuron: the graph dir, turns.jsonl and backups all follow it.
os.environ["NS_GRAPHS_DIR"] = _TMP
os.environ["NEURON_NO_DOTENV"] = "1"
# The saved results are mpnet's: the gate compares code, not models. Granite
# became the default on 2026-12-11; measure another model by setting it.
os.environ.setdefault("NS_EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
sys.path.insert(0, str(_HERE.parent / "src"))


def sig(text: str) -> str:
    return text[:SIG]


def load(path: pathlib.Path = SET) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def shown(answer: str, facts: list[dict]) -> set[str]:
    # A fact with a gist is shown by its gist, not its text (Neuron renders it so).
    return {f["id"] for f in facts
            if sig(f["text"]) in answer or (f.get("gist") and sig(f["gist"]) in answer)}


async def _call(S, tool: str, args: dict) -> str:
    return (await S.call_tool(tool, args))[0].text


async def _query_args(S, mode: str, text: str) -> dict:
    q = " ".join(text.split())[:300]          # what the hook sends
    if mode == "message":
        return {"topic": q}
    try:
        ex = json.loads(await _call(S, "extract", {"text": q}) or "{}")
    except (ValueError, TypeError):
        ex = {}
    return {"topic": str(ex.get("topic") or q[:120]),
            "keywords": [str(k) for k in (ex.get("keywords") or [])][:5]}


async def _flash(S, text: str, facts: list) -> str:
    """What GM's flash would show (ADR-016 D2): the bench fact id, or ""."""
    q = " ".join(text.split())[:300]
    out = await _call(S, "forgotten", {"facts": True, "near": q, "top_n": 1})
    hit = shown(out, facts)
    return next(iter(hit)) if hit else ""


def doubt(S, g, args: dict, missed: list[dict] = ()) -> dict:
    """Doubt signals (Neuron idea #df457f4a), measured before anything acts on
    them: the best fact's score and its lead on the second. Same query and
    scoring as pre_turn's fact recall, without the floor and the cut.
    ``missed_rank``: where each missed fact sits in that full ranking — near the
    cut, a wider search would bring it; far down, it would not."""
    q = " ".join([str(args.get("topic", ""))] + [str(k) for k in args.get("keywords", [])]).strip()
    hits = S._fact_hits(q, g, 10**6, -9.0, 99.0)
    sc = [s for _f, s, _k in hits]
    pos = {sig(f["text"]): i + 1 for i, (f, _s, _k) in enumerate(hits)}
    top1 = sc[0] if sc else 0.0
    return {"top1": top1, "margin": round(top1 - (sc[1] if len(sc) > 1 else 0.0), 4),
            "missed_rank": [pos.get(sig(f["text"])) for f in missed]}


def auc(low: list[float], high: list[float]) -> "float | None":
    """P(a message that missed a fact has a lower signal than one that did not):
    0.5 is no signal, 1.0 a signal that separates them perfectly."""
    pairs = [(a < b) + 0.5 * (a == b) for a in low for b in high]
    return round(sum(pairs) / len(pairs), 2) if pairs else None


async def run_mode(mode: str, data: dict) -> dict:
    from neuron import server as S
    from neuron.registry import GraphRegistry
    S._g = GraphRegistry(graphs_dir=str(pathlib.Path(_TMP) / mode))
    S.TURSO_ENGINE = False
    S._turn_search_cache.clear()
    facts = data["facts"]
    for f in facts:   # one turn per fact, the ADR-015 call: facts only
        await _call(S, "store_turn", {"facts": [
            {"kind": f["kind"], "text": f["text"], "concepts": f["concepts"],
             **({"evidence": f["evidence"]} if f.get("evidence") else {}),
             **({"gist": f["gist"]} if f.get("gist") else {})}]})
    g = S._g.get()
    # Habits and facts about the user go to the user graph (2026-11-26): the
    # checks below read both, and both get warm vectors.
    u = S._g.get(S.USER_CONTEXT)
    graphs = [g] if u is g else [g, u]
    # Past 64 new texts the recall vectors are built in a background thread, and
    # until then the vector search returns nothing. Measure a warm daemon.
    from neuron import search as _search
    for gr in graphs:
        _search._search_recall("warm", 1, gr)
        while _search._recall_warming:
            await asyncio.sleep(0.1)
        _search._ensure_recall_vecs(gr)
        while _search._recall_warming:
            await asyncio.sleep(0.1)
    kept = {e["text"] for gr in graphs for eps in gr.episodes.values() for e in eps}
    # a procedure's text gains its evidence when stored (ADR-022 D3)
    stored = sum(1 for f in facts if any(k.startswith(f["text"].rstrip(".")) for k in kept))
    # A set fact stored under another kind measures something else: on 2026-11-17
    # D3 turned the set's procedures into `fact` and the bench quietly fell back.
    by_text = {gf["text"]: gf["kind"] for gr in graphs for gf in gr.facts.values()}
    wrong = [f["id"] for f in facts if not any(t.startswith(f["text"].rstrip(".")) and k == f["kind"]
                                               for t, k in by_text.items())]
    if wrong:
        raise SystemExit(f"bench: stored under another kind than the set's: {wrong}")

    rows, found, expected, full, noise, chars, flashes = [], 0, 0, 0, 0, 0, 0
    for m in data["messages"]:
        qa = await _query_args(S, mode, m["text"])
        ans = await _call(S, "pre_turn", qa)
        got = shown(ans, facts)
        exp = set(m["expect"])
        found += len(got & exp)
        expected += len(exp)
        full += exp <= got
        noise += len(got - exp)
        chars += len(ans)
        fl = await _flash(S, m["text"], facts)
        flashes += bool(fl)
        rows.append({"id": m["id"], "found": sorted(got & exp), "missed": sorted(exp - got),
                     "noise": sorted(got - exp), "flash": fl,
                     **doubt(S, g, qa, [f for f in facts if f["id"] in exp - got]), "answer": ans})
    off = off_flash = 0
    for o in data["off_topic"]:
        qa = await _query_args(S, mode, o["text"])
        ans = await _call(S, "pre_turn", qa)
        got = shown(ans, facts)
        off += len(got)
        fl = await _flash(S, o["text"], facts)
        off_flash += bool(fl)
        rows.append({"id": o["id"], "found": [], "missed": [], "noise": sorted(got),
                     "flash": fl, **doubt(S, g, qa), "answer": ans})
    # Real messages that need no procedure: the common case. A procedure shown
    # there is pure cost, and off_topic (invented messages) cannot see it.
    procs = {f["id"] for f in facts if f["kind"] == "procedure"}
    quiet = 0
    for o in data.get("quiet", []):
        qa = await _query_args(S, mode, o["text"])
        ans = await _call(S, "pre_turn", qa)
        got = shown(ans, facts) & procs
        quiet += len(got)
        rows.append({"id": o["id"], "found": [], "missed": [], "noise": sorted(got),
                     "flash": "", **doubt(S, g, qa), "answer": ans})
    n = len(data["messages"])
    on = rows[:n]
    miss = [r for r in on if r["missed"]]
    full_rows = [r for r in on if not r["missed"]]
    doubt_auc = {s: auc([r[s] for r in miss], [r[s] for r in full_rows]) for s in ("top1", "margin")}
    return {"mode": mode, "stored": stored, "facts": len(facts),
            "recall": round(found / expected, 3), "found": found, "expected": expected,
            "full": full, "messages": n, "noise": round(noise / n, 2),
            "off_topic": off, "chars": round(chars / n),
            "quiet": len(data.get("quiet", [])), "quiet_procs": quiet,
            "flashes": flashes, "off_topic_flashes": off_flash,
            "doubt_auc": doubt_auc, "doubt_groups": [len(miss), len(full_rows)], "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mode", choices=MODES, action="append")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every answer")
    ap.add_argument("--set", default=str(SET), help="the recall set (default recall.json)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")   # answers carry emoji; a Windows console is cp1252
    data = load(pathlib.Path(a.set))
    results = [asyncio.run(run_mode(m, data)) for m in (a.mode or MODES)]
    if a.json:
        print(json.dumps({"set": pathlib.Path(a.set).name, "set_version": data["version"], "results": results},
                         ensure_ascii=False, indent=1))
        return 0
    for r in results:
        print(f"\n== {r['mode']}: stored {r['stored']}/{r['facts']}  "
              f"recall {r['recall']:.0%} ({r['found']}/{r['expected']})  "
              f"full {r['full']}/{r['messages']}  noise {r['noise']}/msg  "
              f"off_topic {r['off_topic']}  chars {r['chars']}/msg  "
              f"flash {r['flashes']}/{r['messages']} (off-topic {r['off_topic_flashes']})"
              + (f"  quiet: {r['quiet_procs']} procedures on {r['quiet']} msgs" if r["quiet"] else ""))
        print(f"   doubt AUC (missed {r['doubt_groups'][0]} vs complete {r['doubt_groups'][1]}): "
              f"top1 {r['doubt_auc']['top1']}  margin {r['doubt_auc']['margin']}  (0.5 = no signal)")
        for row in r["rows"]:
            print(f"  {row['id']:4} found {','.join(row['found']) or '-':12} "
                  f"missed {','.join(row['missed']) or '-':12} noise {','.join(row['noise']) or '-':12} "
                  f"flash {row['flash'] or '-':4} top1 {row['top1']:.2f} margin {row['margin']:.2f}")
            if a.verbose:
                print("       " + row["answer"].replace("\n", "\n       "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
