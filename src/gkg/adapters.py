"""Implementasi nyata Fetcher dan Store: HTTP, S3, dan folder lokal."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path


class HttpFetcher:
    def __init__(self, timeout_s: float = 60.0):
        self.timeout_s = timeout_s

    def fetch(self, url: str) -> bytes | None:
        req = urllib.request.Request(url, headers={"User-Agent": "gdelt-telco-pipeline"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise


class S3Store:
    def __init__(self, bucket: str, client=None):
        import boto3  # sudah tersedia di runtime Python Lambda

        self.bucket = bucket
        self.s3 = client or boto3.client("s3")

    def get_json(self, key: str) -> dict | None:
        try:
            obj = self.s3.get_object(Bucket=self.bucket, Key=key)
        except self.s3.exceptions.NoSuchKey:
            return None
        return json.loads(obj["Body"].read())

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def get_bytes(self, key: str) -> bytes | None:
        try:
            obj = self.s3.get_object(Bucket=self.bucket, Key=key)
        except self.s3.exceptions.NoSuchKey:
            return None
        return obj["Body"].read()

    def list_keys(self, prefix: str) -> list[str]:
        keys: list[str] = []
        paginator = self.s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(item["Key"] for item in page.get("Contents", []))
        return sorted(keys)


class LocalStore:
    """Meniru S3 dengan folder lokal, untuk uji coba di laptop."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def get_json(self, key: str) -> dict | None:
        p = self.root / key
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get_bytes(self, key: str) -> bytes | None:
        p = self.root / key
        return p.read_bytes() if p.exists() else None

    def list_keys(self, prefix: str) -> list[str]:
        base = self.root / prefix
        if not base.is_dir():
            return []
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file())
