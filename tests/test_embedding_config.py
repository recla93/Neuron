"""E0.1 — configurable embedding model/dimension.

- VECTOR_DIM is read from NS_EMBED_DIM (default 384) — pure stdlib, runs anywhere.
- NS_EMBED_MODEL selects the fastembed model (default = the English all-MiniLM-L6-v2
  for backward compatibility). The dimension guard in _get_embedding trips when a
  model's width disagrees with VECTOR_DIM. These need the server module (mcp), so
  they importorskip.
"""

import importlib
import os
import sys

import pytest

_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_src = os.path.join(_project_root, "src")
if _src not in sys.path:
    sys.path.insert(0, _src)


# --- VECTOR_DIM via NS_EMBED_DIM (no heavy deps) ----------------------------

_PIN = os.environ.get("NS_EMBED_MODEL")     # conftest's model, put back after a test moves it


def _unpin(*mods):
    if _PIN:
        os.environ["NS_EMBED_MODEL"] = _PIN
    else:
        os.environ.pop("NS_EMBED_MODEL", None)
    for mod in mods:
        importlib.reload(mod)


def test_vector_dim_follows_the_model():
    """The width comes from the model (granite 384 by default since 2026-12-11,
    mpnet 768): choosing a model is enough, NS_EMBED_DIM only for another one."""
    import neuron.models as m
    os.environ.pop("NS_EMBED_DIM", None)
    try:
        for model, dim in (("", 384), ("sentence-transformers/paraphrase-multilingual-mpnet-base-v2", 768)):
            if model:
                os.environ["NS_EMBED_MODEL"] = model
            else:
                os.environ.pop("NS_EMBED_MODEL", None)
            importlib.reload(m)
            assert m.VECTOR_DIM == dim, model
    finally:
        _unpin(m)



def test_thresholds_follow_the_model_scale(monkeypatch):
    """mpnet-tuned thresholds are carried to the active model's cosine scale
    (2026-12-08): identity on mpnet, MiniLM a little lower, monotonic, (1, 1) kept."""
    import neuron.models as m
    monkeypatch.setattr(m, "EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
    assert m.sim(0.60) == 0.60
    monkeypatch.setattr(m, "EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    assert m.sim(0.60) == 0.58 and m.sim(0.40) == 0.374
    xs = [k / 100 for k in range(0, 101)]
    ys = [m.sim(x) for x in xs]
    assert ys == sorted(ys) and ys[0] == 0.0 and ys[-1] == 1.0
    monkeypatch.setattr(m, "EMBED_MODEL", "some/unknown-model")
    assert m.sim(0.43) == 0.43


def test_granite_profile(monkeypatch):
    """Granite's compressed scale (2026-12-08): positions through its knots,
    margins and bonuses through its slope, bench-tuned values win."""
    import neuron.models as m
    monkeypatch.setattr(m, "EMBED_MODEL", "ibm-granite/granite-embedding-97m-multilingual-r2")
    assert m.sim(0.40) == 0.798 and m.gap(0.15) == 0.0375
    assert m.tuned("fact_floor", 0.40) == 0.82 and m.tuned("dejavu", 0.60) == 0.865
    assert m.tuned("anything_else", 0.60) == m.sim(0.60) == 0.858
    monkeypatch.setattr(m, "EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
    assert m.gap(0.15) == 0.15 and m.tuned("fact_floor", 0.40) == 0.40


def test_custom_onnx_model_is_registered_once():
    """A model of CUSTOM_ONNX is added to fastembed before the first load, once."""
    pytest.importorskip("fastembed.common.model_description")
    from neuron.search import register_custom
    calls = []

    class FakeTE:
        listed = []

        @classmethod
        def list_supported_models(cls):
            return cls.listed

        @classmethod
        def add_custom_model(cls, model, **kw):
            calls.append((model, kw["model_file"]))
            cls.listed.append({"model": model})

    name = "ibm-granite/granite-embedding-97m-multilingual-r2"
    register_custom(FakeTE, name)
    register_custom(FakeTE, name)
    register_custom(FakeTE, "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
    assert calls == [(name, "onnx/model.onnx")]

def test_vector_dim_env_override():
    os.environ["NS_EMBED_DIM"] = "256"
    try:
        import neuron.models as m
        importlib.reload(m)
        assert m.VECTOR_DIM == 256
    finally:
        os.environ.pop("NS_EMBED_DIM", None)
        import neuron.models as m
        importlib.reload(m)  # restore default for other tests


# --- NS_EMBED_MODEL selection + dim guard (need the server module) ----------

def test_embed_model_default_is_granite():
    # ADR-001: multilingual (EN+IT); granite since 2026-12-11, as the installers.
    pytest.importorskip("mcp")
    pytest.importorskip("fastembed")
    os.environ.pop("NS_EMBED_MODEL", None)
    import neuron.models as m
    import neuron.server as srv
    try:
        importlib.reload(m)
        importlib.reload(srv)
        assert srv.NS_EMBED_MODEL == "ibm-granite/granite-embedding-97m-multilingual-r2"
    finally:
        _unpin(m, srv)


def test_embed_model_env_override():
    pytest.importorskip("mcp")
    pytest.importorskip("fastembed")
    os.environ["NS_EMBED_MODEL"] = "intfloat/multilingual-e5-small"
    import neuron.models as m
    import neuron.server as srv
    try:
        importlib.reload(m)          # the server takes the name from models.py
        importlib.reload(srv)
        assert srv.NS_EMBED_MODEL == "intfloat/multilingual-e5-small"
    finally:
        _unpin(m, srv)


def test_dim_mismatch_raises_clear_error(monkeypatch):
    pytest.importorskip("mcp")
    pytest.importorskip("fastembed")
    import neuron.server as srv
    importlib.reload(srv)

    class _FakeEmbedder:
        def embed(self, texts, **_kw):  # batch_size, as fastembed
            # wrong width on purpose (VECTOR_DIM is 384)
            return [[0.0] * 7 for _ in texts]

    # monkeypatch, not assignment: a plain `srv._embedder = ...` outlived the
    # test, and every later test embedded with seven zeros (2026-11-08: the
    # fact recall of three other files saw only a 0.0 cosine).
    monkeypatch.setattr(srv, "_embedder", _FakeEmbedder())
    monkeypatch.setattr(srv, "_embed_dim_checked", False)
    with pytest.raises(RuntimeError) as exc:
        srv._get_embedding("hello")
    msg = str(exc.value)
    assert "7-dim" in msg and "VECTOR_DIM" in msg


def test_message_store_is_per_model(monkeypatch, tmp_path):
    """Two 384-dim models never share the message store (2026-12-08)."""
    from neuron import search
    srv = search._S()
    monkeypatch.setattr(srv, "NS_EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
    assert search._msg_path(str(tmp_path), 768).endswith("msgvecs_768.f16")
    names = set()
    for m in ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
              "ibm-granite/granite-embedding-97m-multilingual-r2"):
        monkeypatch.setattr(srv, "NS_EMBED_MODEL", m)
        names.add(search._msg_path(str(tmp_path), 384))
    assert len(names) == 2
    # granite became the default (2026-12-11): its file keeps the name it had
    assert any(n.endswith("msgvecs_384_granite-embedding-97m-multilingual-r2.f16") for n in names), names


def test_unsim_inverts_sim(monkeypatch):
    """The deja vu gate is read back on mpnet's scale (2026-12-08)."""
    import neuron.models as m
    for model in ("ibm-granite/granite-embedding-97m-multilingual-r2",
                  "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"):
        monkeypatch.setattr(m, "EMBED_MODEL", model)
        for t in (0.0, 0.2, 0.4, 0.6, 0.85, 1.0):
            assert abs(m.unsim(m.sim(t)) - t) < 0.002, (model, t)
    monkeypatch.setattr(m, "EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
    assert m.unsim(0.73) == 0.73
