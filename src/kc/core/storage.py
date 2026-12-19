import asyncio
import io
import threading
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import UploadFile

from src.kc.core.config import settings

LOCAL_STORAGE_ROOT = Path(".local_storage")
UPLOAD_HANDOFF_MAX_BYTES = 32 * 1024 * 1024
UPLOAD_HANDOFF_TTL_SECONDS = 180.0


class _UploadByteHandoff:
    """Bounded, single-consume in-process TTL cache for freshly uploaded document bytes."""

    def __init__(
        self,
        *,
        max_bytes: int = UPLOAD_HANDOFF_MAX_BYTES,
        ttl_seconds: float = UPLOAD_HANDOFF_TTL_SECONDS,
    ) -> None:
        self._max_bytes = max(1, int(max_bytes))
        self._ttl_seconds = float(ttl_seconds)
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._total_bytes = 0

    def _evict_expired_locked(self, now: float) -> None:
        expired = [k for k, (exp, _) in self._entries.items() if now >= exp]
        for k in expired:
            _, blob = self._entries.pop(k)
            self._total_bytes -= len(blob)

    def stash(self, path: str, data: bytes) -> None:
        size = len(data)
        if not path or size == 0 or size > self._max_bytes:
            return
        now = time.monotonic()
        with self._lock:
            self._evict_expired_locked(now)
            prev = self._entries.pop(path, None)
            if prev is not None:
                self._total_bytes -= len(prev[1])
            while self._entries and (self._total_bytes + size) > self._max_bytes:
                _, (_, evicted) = self._entries.popitem(last=False)
                self._total_bytes -= len(evicted)
            self._entries[path] = (now + self._ttl_seconds, data)
            self._total_bytes += size

    def take(self, path: str) -> bytes | None:
        if not path:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._entries.pop(path, None)
            if entry is None:
                return None
            exp, blob = entry
            self._total_bytes -= len(blob)
            if now >= exp:
                return None
            return blob

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._total_bytes = 0


_upload_handoff = _UploadByteHandoff()


def stash_upload_bytes(path: str, data: bytes) -> None:
    _upload_handoff.stash(path, data)


def take_cached_upload_bytes(path: str) -> bytes | None:
    return _upload_handoff.take(path)


def clear_upload_byte_cache() -> None:
    _upload_handoff.clear()

_s3_client = None
_BUCKET_READY = False


def _s3():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 3},
            ),
        )
    return _s3_client


# Keyless GCS: endpoint is GCS and no HMAC key configured -> native client on ADC.
_endpoint_host = (urlparse(settings.s3_endpoint).hostname or settings.s3_endpoint.strip()).lower()
_USE_NATIVE_GCS = _endpoint_host == "storage.googleapis.com" and not settings.s3_access_key
_gcs_bucket = None


def _gcs():
    global _gcs_bucket
    if _gcs_bucket is None:
        from google.cloud import storage as gcs

        _gcs_bucket = gcs.Client().bucket(settings.s3_bucket)
    return _gcs_bucket


def _effective_backend() -> str:
    if settings.storage_backend:
        return settings.storage_backend
    if _USE_NATIVE_GCS:
        return "gcs"
    return "s3"


def _local_path(path: str) -> Path:
    target = (LOCAL_STORAGE_ROOT / settings.s3_bucket / path).resolve()
    root = (LOCAL_STORAGE_ROOT / settings.s3_bucket).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Invalid storage path")
    return target


def _ensure_bucket_sync() -> None:
    global _BUCKET_READY
    if _BUCKET_READY:
        return
    client = _s3()
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in ("404", "NoSuchBucket"):
            client.create_bucket(Bucket=settings.s3_bucket)
        else:
            raise
    _BUCKET_READY = True


def _write_local(file_obj, path: str) -> None:
    file_obj.seek(0)
    dest = _local_path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(file_obj.read())


def _read_local(path: str) -> bytes:
    dest = _local_path(path)
    if not dest.is_file():
        raise FileNotFoundError(f"Local storage object not found: {path}")
    return dest.read_bytes()


def _upload_sync(file_obj, content_type: str | None, path: str) -> None:
    backend = _effective_backend()
    if backend == "gcs":
        file_obj.seek(0)
        _gcs().blob(path).upload_from_file(file_obj, content_type=content_type or "application/octet-stream")
        return
    if backend == "local":
        _write_local(file_obj, path)
        return
    _ensure_bucket_sync()
    file_obj.seek(0)
    _s3().upload_fileobj(
        file_obj,
        settings.s3_bucket,
        path,
        ExtraArgs={"ContentType": content_type or "application/octet-stream"},
    )


def _download_sync(path: str) -> bytes:
    backend = _effective_backend()
    if backend == "gcs":
        return _gcs().blob(path).download_as_bytes()
    if backend == "local":
        return _read_local(path)
    obj = _s3().get_object(Bucket=settings.s3_bucket, Key=path)
    return obj["Body"].read()


async def download_file(path: str) -> bytes:
    return await asyncio.to_thread(_download_sync, path)


def _upload_bytes_sync(data: bytes, content_type: str | None, path: str) -> None:
    _upload_sync(io.BytesIO(data), content_type, path)


async def upload_file(file: UploadFile, path: str):
    await file.seek(0)
    data = await file.read()
    await file.seek(0)
    await asyncio.to_thread(_upload_bytes_sync, data, file.content_type, path)
    stash_upload_bytes(path, data)


async def upload_bytes(data: bytes, content_type: str, path: str) -> None:
    await asyncio.to_thread(_upload_bytes_sync, data, content_type, path)
    stash_upload_bytes(path, data)
