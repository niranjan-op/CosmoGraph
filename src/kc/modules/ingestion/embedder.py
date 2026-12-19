"""Local 768-dim text embeddings via INT8-quantized ONNX Runtime (`BAAI/bge-base-en-v1.5`).

Runs locally on CPU via `onnxruntime` + HuggingFace `tokenizers` (MIT / Apache-2.0, zero PyTorch)
with CLS pooling and L2 normalization. Keeps `settings.embed_model` ("BAAI/bge-base-en-v1.5") as
the DB model tag so existing `vector(768)` rows remain compatible without re-indexing.
"""
from __future__ import annotations

import asyncio
import os
import threading
from typing import Any

import numpy as np

from src.kc.core.config import settings

EMBED_DIMS = 768
EMBED_MAX_LENGTH = 512
EMBED_MINIBATCH_SIZE = 8
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_MODEL_LOCK = threading.Lock()
_INFER_LOCK = threading.Lock()
# Cache key: (repo_id, onnx_filename) -> (tokenizer, ort_session, input_names)
_LOADED_MODELS: dict[tuple[str, str], tuple[Any, Any, set[str]]] = {}


def _resolve_onnx_source(model_name: str) -> tuple[str, str]:
    """Map logical `embed_model` (e.g. `BAAI/bge-base-en-v1.5`) to its INT8 ONNX HuggingFace repo/file."""
    configured_logical = (settings.embed_model or "").strip()
    if model_name == configured_logical or model_name == "BAAI/bge-base-en-v1.5":
        return settings.embed_onnx_repo, settings.embed_onnx_filename
    return model_name, settings.embed_onnx_filename


def _download_onnx_assets(repo_id: str, onnx_filename: str) -> tuple[str, str]:
    from huggingface_hub import hf_hub_download

    offline = os.environ.get("HF_HUB_OFFLINE", "").strip().lower() in {"1", "true", "yes"}
    # Try local HF cache first so restarts never make redundant HEAD requests to huggingface.co
    # or emit unauthenticated HF_TOKEN warnings once weights are already cached on disk.
    try:
        model_path = hf_hub_download(repo_id=repo_id, filename=onnx_filename, local_files_only=True)
        tokenizer_path = hf_hub_download(repo_id=repo_id, filename="tokenizer.json", local_files_only=True)
        return model_path, tokenizer_path
    except Exception:
        if offline:
            raise
    model_path = hf_hub_download(repo_id=repo_id, filename=onnx_filename, local_files_only=False)
    tokenizer_path = hf_hub_download(repo_id=repo_id, filename="tokenizer.json", local_files_only=False)
    return model_path, tokenizer_path


def _get_local_embedder(model_name: str) -> tuple[Any, Any, set[str]]:
    repo_id, onnx_filename = _resolve_onnx_source(model_name)
    cache_key = (repo_id, onnx_filename)
    with _MODEL_LOCK:
        cached = _LOADED_MODELS.get(cache_key)
        if cached is not None:
            return cached

        import onnxruntime as ort
        from tokenizers import Tokenizer

        model_path, tokenizer_path = _download_onnx_assets(repo_id, onnx_filename)

        tokenizer = Tokenizer.from_file(tokenizer_path)
        tokenizer.enable_truncation(max_length=EMBED_MAX_LENGTH)
        pad_id = tokenizer.token_to_id("[PAD]")
        tokenizer.enable_padding(
            pad_id=pad_id if pad_id is not None else 0,
            pad_token="[PAD]",
        )

        sess_options = ort.SessionOptions()
        threads = max(1, int(settings.embed_onnx_threads))
        sess_options.intra_op_num_threads = threads
        sess_options.inter_op_num_threads = 1
        # Release temporary CPU buffers between minibatches instead of hoarding peak arena RAM on low-memory workers.
        sess_options.enable_cpu_mem_arena = False
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        session = ort.InferenceSession(
            model_path,
            sess_options=sess_options,
            providers=["CPUExecutionProvider"],
        )
        input_names = {inp.name for inp in session.get_inputs()}

        loaded = (tokenizer, session, input_names)
        _LOADED_MODELS[cache_key] = loaded
        return loaded


def preload_embedder(model_name: str | None = None) -> None:
    """Download/cache ONNX weights and tokenizer (used during Docker build or worker warmup)."""
    repo_id, onnx_filename = _resolve_onnx_source(model_name or settings.embed_model)
    _download_onnx_assets(repo_id, onnx_filename)


def warm_embedder(model_name: str | None = None) -> None:
    """Eagerly load tokenizer and ONNX InferenceSession into memory at ingest worker startup."""
    _get_local_embedder(model_name or settings.embed_model)


def _encode_texts_sync(texts: list[str], model_name: str) -> list[list[float]]:
    if not texts:
        return []

    tokenizer, session, input_names = _get_local_embedder(model_name)
    indexed = sorted(range(len(texts)), key=lambda i: len(texts[i])) if len(texts) > 1 else [0]
    results: list[list[float] | None] = [None] * len(texts)

    with _INFER_LOCK:
        for start in range(0, len(indexed), EMBED_MINIBATCH_SIZE):
            batch_idx = indexed[start : start + EMBED_MINIBATCH_SIZE]
            batch_texts = [texts[i] for i in batch_idx]
            encodings = tokenizer.encode_batch(batch_texts)
            input_ids = np.asarray([enc.ids for enc in encodings], dtype=np.int64)
            attention_mask = np.asarray([enc.attention_mask for enc in encodings], dtype=np.int64)

            feed: dict[str, np.ndarray] = {}
            if "input_ids" in input_names:
                feed["input_ids"] = input_ids
            if "attention_mask" in input_names:
                feed["attention_mask"] = attention_mask
            if "token_type_ids" in input_names:
                feed["token_type_ids"] = np.asarray([enc.type_ids for enc in encodings], dtype=np.int64)

            outputs = session.run(None, feed)
            token_embeddings = np.asarray(outputs[0], dtype=np.float32)

            # BGE models use CLS pooling (first token of last_hidden_state) + L2 normalization.
            pooled = token_embeddings[:, 0, :] if token_embeddings.ndim == 3 else token_embeddings

            if pooled.shape[-1] != EMBED_DIMS:
                raise ValueError(
                    f"Embedding model {model_name!r} returned {pooled.shape[-1]} dims, expected EMBED_DIMS={EMBED_DIMS}"
                )
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            normalized = (pooled / np.maximum(norms, 1e-12)).tolist()
            for orig_i, vec in zip(batch_idx, normalized, strict=True):
                results[orig_i] = vec

    return [v for v in results if v is not None]


async def embed_documents(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    raw_vecs = await asyncio.to_thread(_encode_texts_sync, texts, settings.embed_model)
    if any(not v for v in raw_vecs):
        raise ValueError("embedding model returned no vector")
    return raw_vecs


async def embed_document(text: str) -> list[float]:
    vecs = await embed_documents([text])
    return vecs[0]


async def embed_query(text: str) -> list[float]:
    model_name = settings.embed_model
    query_input = f"{BGE_QUERY_PREFIX}{text}" if "bge" in model_name.lower() else text
    raw_vecs = await asyncio.to_thread(_encode_texts_sync, [query_input], model_name)
    if not raw_vecs or not raw_vecs[0]:
        raise ValueError("embedding model returned no vector")
    return raw_vecs[0]
