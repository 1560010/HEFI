"""Local file cache for HTTP responses and downloads."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class CacheEntry:
    path: Path
    meta_path: Path
    hit: bool


class FileCache:
    """Content-addressed filesystem cache keyed by source + logical key."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _paths(self, source_id: str, key: str, suffix: str) -> tuple[Path, Path]:
        digest = _sha256_text(f"{source_id}:{key}")
        folder = self.root / source_id / digest[:2]
        folder.mkdir(parents=True, exist_ok=True)
        body = folder / f"{digest}{suffix}"
        meta = folder / f"{digest}.meta.json"
        return body, meta

    def get(self, source_id: str, key: str, suffix: str = ".bin") -> CacheEntry | None:
        body, meta = self._paths(source_id, key, suffix)
        if body.exists() and meta.exists():
            return CacheEntry(path=body, meta_path=meta, hit=True)
        return None

    def put_bytes(
        self,
        source_id: str,
        key: str,
        content: bytes,
        *,
        suffix: str = ".bin",
        url: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> CacheEntry:
        body, meta = self._paths(source_id, key, suffix)
        body.write_bytes(content)
        payload = {
            "source_id": source_id,
            "key": key,
            "url": url,
            "bytes": len(content),
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "extra": extra or {},
        }
        meta.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return CacheEntry(path=body, meta_path=meta, hit=False)

    def put_text(
        self,
        source_id: str,
        key: str,
        text: str,
        *,
        suffix: str = ".txt",
        url: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> CacheEntry:
        return self.put_bytes(
            source_id,
            key,
            text.encode("utf-8"),
            suffix=suffix,
            url=url,
            extra=extra,
        )

    def read_meta(self, meta_path: Path) -> dict[str, Any]:
        return json.loads(meta_path.read_text(encoding="utf-8"))
