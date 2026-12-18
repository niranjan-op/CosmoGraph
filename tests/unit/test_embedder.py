import math
from types import SimpleNamespace

import numpy as np

from src.kc.core.config import settings
from src.kc.modules.ingestion import embedder


async def test_embed_document_uses_local_model(monkeypatch):
    calls: list[list[str]] = []

    def fake_encode_sync(texts: list[str], model_name: str) -> list[list[float]]:
        calls.append(texts)
        return [[0.6, 0.8] + [0.0] * (embedder.EMBED_DIMS - 2) for _ in texts]

    monkeypatch.setattr(embedder, "_encode_texts_sync", fake_encode_sync)

    vec = await embedder.embed_document("hello world")

    assert len(vec) == embedder.EMBED_DIMS == 768
    assert math.isclose(vec[0], 0.6, rel_tol=1e-6)
    assert math.isclose(vec[1], 0.8, rel_tol=1e-6)
    assert calls == [["hello world"]]


async def test_embed_query_adds_bge_instruction_prefix(monkeypatch):
    captured: list[str] = []

    def fake_encode_sync(texts: list[str], model_name: str) -> list[list[float]]:
        captured.extend(texts)
        return [[1.0] + [0.0] * (embedder.EMBED_DIMS - 1) for _ in texts]

    monkeypatch.setattr(embedder, "_encode_texts_sync", fake_encode_sync)
    monkeypatch.setattr(settings, "embed_model", "BAAI/bge-base-en-v1.5")

    vec = await embedder.embed_query("how do links work?")

    assert len(vec) == 768
    assert math.isclose(math.hypot(*vec), 1.0, rel_tol=1e-6)
    assert captured[0].startswith("Represent this sentence for searching relevant passages: ")
    assert captured[0].endswith("how do links work?")


def test_onnx_embedder_cls_pools_and_l2_normalizes(monkeypatch):
    captured_feed: dict[str, np.ndarray] = {}

    class FakeTokenizer:
        def encode_batch(self, texts: list[str]):
            return [SimpleNamespace(ids=[101, 200, 102], attention_mask=[1, 1, 1], type_ids=[0, 0, 0]) for _ in texts]

    class FakeOrtSession:
        def run(self, _outputs, feed: dict[str, np.ndarray]):
            captured_feed.update(feed)
            # Shape: (batch=2, seq=3, dim=768); CLS token is [3.0, 4.0, 0, ...] -> L2 norm = [0.6, 0.8, 0, ...]
            arr = np.zeros((len(feed["input_ids"]), 3, embedder.EMBED_DIMS), dtype=np.float32)
            arr[:, 0, 0] = 3.0
            arr[:, 0, 1] = 4.0
            arr[:, 1, 0] = 99.0  # Non-CLS token must be ignored
            return [arr]

    monkeypatch.setattr(
        embedder,
        "_get_local_embedder",
        lambda _model_name: (FakeTokenizer(), FakeOrtSession(), {"input_ids", "attention_mask", "token_type_ids"}),
    )

    vecs = embedder._encode_texts_sync(["first", "second"], "BAAI/bge-base-en-v1.5")

    assert len(vecs) == 2
    assert len(vecs[0]) == embedder.EMBED_DIMS == 768
    assert math.isclose(vecs[0][0], 0.6, rel_tol=1e-5)
    assert math.isclose(vecs[0][1], 0.8, rel_tol=1e-5)
    assert math.isclose(math.hypot(*vecs[0]), 1.0, rel_tol=1e-5)
    assert set(captured_feed.keys()) == {"input_ids", "attention_mask", "token_type_ids"}
    assert captured_feed["input_ids"].dtype == np.int64


def test_resolve_onnx_source_maps_bge_to_int8_repo():
    repo, filename = embedder._resolve_onnx_source("BAAI/bge-base-en-v1.5")
    assert repo == settings.embed_onnx_repo == "Qdrant/bge-base-en-v1.5-onnx-Q"
    assert filename == settings.embed_onnx_filename == "model_optimized.onnx"


def test_default_embed_model_uses_local_bge_int8_onnx():
    assert settings.embed_model == "BAAI/bge-base-en-v1.5"
    assert settings.embed_onnx_repo == "Qdrant/bge-base-en-v1.5-onnx-Q"
    assert settings.embed_onnx_filename == "model_optimized.onnx"
