"""Private document storage. Files are never web-served; downloads go through the
authorised API endpoint. Filesystem backend for a private volume, S3-compatible for object storage."""
import hashlib
import io
import re
import uuid
import zipfile
from pathlib import Path
from typing import Protocol

from fastapi import HTTPException, UploadFile

from .config import get_settings


class Storage(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def check(self) -> None: ...


class FilesystemStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("invalid storage key")
        return p

    def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)  # atomic: a retried write never leaves a partial file

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def check(self) -> None:
        probe = self.root / ".healthcheck"
        probe.write_text("ok")


class S3Storage:
    def __init__(self) -> None:
        import boto3
        s = get_settings()
        self.bucket = s.s3_bucket
        self.client = boto3.client(
            "s3", endpoint_url=s.s3_endpoint_url or None, region_name=s.s3_region or None,
            aws_access_key_id=s.s3_access_key_id or None, aws_secret_access_key=s.s3_secret_access_key or None)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type,
                               ServerSideEncryption="AES256")

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def check(self) -> None:
        self.client.head_bucket(Bucket=self.bucket)


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = S3Storage() if s.storage_backend == "s3" else FilesystemStorage(s.storage_path)
    return _storage


def new_key(prefix: str, ext: str) -> str:
    u = uuid.uuid4().hex
    return f"{prefix}/{u[:2]}/{u}{ext}"


def safe_filename(name: str | None, fallback: str) -> str:
    name = Path(name or fallback).name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name[:150] or fallback


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def read_upload(file: UploadFile, kind: str) -> bytes:
    """Read an upload with a hard size cap and check the content really is what it claims."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File is larger than {get_settings().max_upload_mb} MB")
    if not data:
        raise HTTPException(422, "File is empty")
    if kind == "pdf":
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
            raise HTTPException(422, "File is not a valid PDF")
    elif kind == "xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                if "xl/workbook.xml" not in names:
                    raise ValueError
                if any(n.endswith("vbaProject.bin") for n in names):
                    raise HTTPException(422, "Macro-enabled workbooks are not accepted")
                if sum(i.file_size for i in z.infolist()) > 50 * 1024 * 1024:
                    raise HTTPException(422, "Workbook is too large when unpacked")
        except (zipfile.BadZipFile, ValueError):
            raise HTTPException(422, "File is not an Excel .xlsx workbook") from None
    return data
