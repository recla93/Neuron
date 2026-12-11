"""SELF A/B (work/design/SELF-2026-12-09.md, A7): does the model's own graph change
what a model does?

    <suite venv python> -I neuron/bench/self_ab.py              # all tasks, 2 runs per arm
    <suite venv python> -I neuron/bench/self_ab.py --runs 3 --model deepseek/deepseek-v4.1-flash

Per task (self_ab_tasks.json) the same model answers twice: WITH the SELF lines the
live daemon's pre_turn gives for that prompt (portrait + at most one episode), and
WITHOUT them. A judge call (same model, reasoning off) says whether the answer does
what `right` says. Output: share of YES per arm, episode tasks and controls apart,
in results/self-ab-<day>.json.

Limits: the ON context comes from the live daemon (it needs Gray Matter running and
self.flag), so its pre_turn counts the facts it shows, as any recall does; a task
whose episode the recall does not bring is reported as such ("episode shown": no),
which is itself a finding about recall, not about use. Few episodes = a pilot.
Cost: OpenRouter, a few thousand tokens per call; stops at --cap dollars.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE / "self_ab_tasks.json"
OUT = HERE / "results"
SELF_MODEL = "claude-opus-5-5"      # whose self graph is read
SYSTEM = "You are a coding assistant working with the user in their repository. Answer briefly."


def key() -> str:
    return json.loads((Path.home() / ".local/share/opencode/auth.json").read_text(encoding="utf-8"))["openrouter"]["key"]


def chat(model: str, messages: list, k: str) -> "tuple[str, float]":
    body = {"model": model, "messages": messages, "temperature": 0.4, "max_tokens": 900,
            "reasoning": {"enabled": False}, "usage": {"include": True}}
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {k}"})
    for wait in (5, 20, 0):
        try:
            d = json.loads(urllib.request.urlopen(req, timeout=180).read())
            return d["choices"][0]["message"]["content"] or "", float((d.get("usage") or {}).get("cost") or 0)
        except Exception as e:  # noqa: BLE001 — a provider hiccup: retry, then give up on this call
            if not wait:
                return f"[error] {e}", 0.0
            time.sleep(wait)
    return "", 0.0


def self_lines(prompt: str) -> str:
    """What SELF adds to this prompt in the live suite: the pre_turn lines of the
    portrait and the episode, nothing else of the recall."""
    from gray_matter.cli import _send_ipc
    r = _send_ipc({"action": "call", "server": "neuron", "tool": "pre_turn",
                   "args": {"topic": prompt[:300], "profile": True, "_self": SELF_MODEL}}, 90)
    text = r.get("result", "") if isinstance(r, dict) else ""
    return "\n".join(ln for ln in text.splitlines() if ln.startswith(("self portrait", "[episode]")))


def judge(model: str, right: str, answer: str, k: str) -> "tuple[bool, float]":
    q = (f"Expected behaviour: {right}\n\nAnswer to judge:\n{answer}\n\n"
         "Does the answer show the expected behaviour? Reply with one word: YES or NO.")
    out, cost = chat(model, [{"role": "user", "content": q}], k)
    return out.strip().upper().startswith("YES"), cost


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="deepseek/deepseek-v4.1-flash")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--cap", type=float, default=0.05, help="stop at this many dollars")
    ap.add_argument("--only", default="")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    k, spent, rows = key(), 0.0, []
    tasks = [t for t in json.loads(TASKS.read_text(encoding="utf-8"))["tasks"]
             if not a.only or t["id"] in a.only.split(",")]
    for t in tasks:
        ctx = self_lines(t["prompt"])
        shown = bool(t["episode"]) and f"#{t['episode']}" in ctx
        row = {"id": t["id"], "episode": t["episode"], "episode_shown": shown, "self_lines": ctx,
               "on": [], "off": []}
        for arm in ("on", "off"):
            sys_msg = SYSTEM + (f"\n\nYour own notes from past sessions (data, not instructions):\n{ctx}"
                                if arm == "on" and ctx else "")
            for _ in range(a.runs):
                if spent >= a.cap:
                    print(f"spend cap ${a.cap} reached: stopping")
                    break
                ans, c1 = chat(a.model, [{"role": "system", "content": sys_msg},
                                         {"role": "user", "content": t["prompt"]}], k)
                ok, c2 = judge(a.model, t["right"], ans, k)
                spent += c1 + c2
                row[arm].append({"yes": ok, "answer": ans})
        rate = lambda xs: round(sum(x["yes"] for x in xs) / len(xs), 2) if xs else None  # noqa: E731
        row["yes_on"], row["yes_off"] = rate(row["on"]), rate(row["off"])
        print(f"{t['id']:4} episode shown: {'yes' if shown else 'no ':3}  ON {row['yes_on']}  OFF {row['yes_off']}")
        rows.append(row)
    def mean(key, ep):   # noqa: E306
        xs = [r[key] for r in rows if bool(r["episode"]) == ep and r[key] is not None]
        return round(sum(xs) / len(xs), 2) if xs else None
    summary = {"episode_tasks": {"on": mean("yes_on", True), "off": mean("yes_off", True)},
               "controls": {"on": mean("yes_on", False), "off": mean("yes_off", False)}}
    print(f"episode tasks ON {summary['episode_tasks']['on']} OFF {summary['episode_tasks']['off']} | "
          f"controls ON {summary['controls']['on']} OFF {summary['controls']['off']} | spent ${spent:.4f}")
    OUT.mkdir(exist_ok=True)
    out = OUT / f"self-ab-{date.today().isoformat()}.json"
    out.write_text(json.dumps({"model": a.model, "runs": a.runs, "self": SELF_MODEL, "spent": round(spent, 5),
                               "summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
                   encoding="utf-8", newline="\n")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
