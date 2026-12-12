import io

from src.kc.core import storage


class _Blob:
    def __init__(self, store, path):
        self.store, self.path = store, path

    def upload_from_file(self, f, content_type):
        self.store[self.path] = (f.read(), content_type)

    def download_as_bytes(self):
        return self.store[self.path][0]


class _Bucket:
    def __init__(self):
        self.store = {}

    def blob(self, path):
        return _Blob(self.store, path)


def test_native_gcs_roundtrip(monkeypatch):
    bucket = _Bucket()
    monkeypatch.setattr(storage, "_USE_NATIVE_GCS", True)
    monkeypatch.setattr(storage, "_gcs", lambda: bucket)

    f = io.BytesIO(b"hello")
    f.read()  # upload must rewind
    storage._upload_sync(f, None, "p/doc.pdf")

    assert bucket.store["p/doc.pdf"] == (b"hello", "application/octet-stream")
    assert storage._download_sync("p/doc.pdf") == b"hello"
