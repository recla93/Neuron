"""Give existing facts their situation from a JSON {fact_id: line} (2026-12-07).

    python backfill_situation.py SITUATIONS.json [--graphs DIR] [--apply]

Dry run by default: says how many active facts without a situation would get one.
Only an ACTIVE fact with an EMPTY situation is touched; text, concepts, status and
dates stay. With --apply, each changed context is saved through the registry.
Run it against a copy first (--graphs), with the daemon's workers stopped for a live graph.
"""
import argparse, json, os, sys

ap = argparse.ArgumentParser()
ap.add_argument("situations")
ap.add_argument("--graphs", default="")
ap.add_argument("--apply", action="store_true")
a = ap.parse_args()
if a.graphs:
    os.environ["NS_GRAPHS_DIR"] = a.graphs
os.environ.setdefault("NEURON_NO_DOTENV", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from neuron import server as S                     # noqa: E402
from neuron.models import SITUATION_MAX_CHARS      # noqa: E402

lines = json.load(open(a.situations, encoding="utf-8"))
total = 0
for ctx in S._g._contexts_on_disk():
    g = S._g.get(ctx)
    n = 0
    for fid, line in lines.items():
        f = g.facts.get(fid)
        if f and f["status"] == "active" and not f.get("situation"):
            f["situation"] = " ".join(str(line).split())[:SITUATION_MAX_CHARS]
            g._fact_conf.add(fid)
            g._dirty = True
            n += 1
    if n:
        print(f"{ctx}: {n} facts")
        total += n
        if a.apply:
            S._g.save(ctx)
print(f"{'applied' if a.apply else 'dry run'}: {total} facts")
