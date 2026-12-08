"""Knots that carry Neuron's thresholds from mpnet's cosine scale to another model's.

    python calibrate_embed.py TEXTS.json MODEL

TEXTS.json: a list of strings like the ones the memory compares (user messages and
facts; a thousand is enough). Both models embed them; for each mpnet threshold the
knot is the value that leaves the same share of text pairs above it in MODEL.
Paste the printed tuple into models._SIM_KNOTS under the model's short name.
"""
import json, sys
import numpy as np
from fastembed import TextEmbedding

REF = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
texts = json.load(open(sys.argv[1], encoding="utf-8"))


def pair_sims(model):
    from neuron.search import register_custom   # granite and the other CUSTOM_ONNX models
    register_custom(TextEmbedding, model)
    v = np.array(list(TextEmbedding(model).embed(texts)), dtype=np.float64)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    return (v @ v.T)[np.triu_indices(len(v), 1)]


ref, other = np.sort(pair_sims(REF)), pair_sims(sys.argv[2])
knots = []
for t in np.arange(0.20, 0.951, 0.05):
    above = len(ref) - np.searchsorted(ref, t)
    if above < 30:          # too few pairs for a stable quantile: the line runs to (1, 1)
        break
    knots.append((round(float(t), 2), round(float(np.quantile(other, 1 - above / len(ref))), 3)))
print(f'"{sys.argv[2].rsplit("/", 1)[-1]}": {tuple(knots)},')
