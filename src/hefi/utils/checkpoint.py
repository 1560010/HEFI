"""Resume / checkpoint helpers for multi-step downloads."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class CheckpointStore:
    """Persist completed work items so collectors can resume after failure."""

    def __init__(self, root: Path, job_name: str) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        safe = job_name.replace("/", "_")
        self.path = self.root / f"{safe}.json"
        self._state: dict[str, Any] = {
            "job_name": job_name,
            "updated_at": None,
            "completed": {},
            "failed": {},
            "meta": {},
        }
        if self.path.exists():
            self._state = json.loads(self.path.read_text(encoding="utf-8"))

    def is_done(self, item_id: str) -> bool:
        return item_id in self._state.get("completed", {})

    def mark_done(self, item_id: str, detail: dict[str, Any] | None = None) -> None:
        self._state.setdefault("completed", {})[item_id] = {
            "at": datetime.now(timezone.utc).isoformat(),
            "detail": detail or {},
        }
        self._state.get("failed", {}).pop(item_id, None)
        self._flush()

    def mark_failed(self, item_id: str, error: str) -> None:
        self._state.setdefault("failed", {})[item_id] = {
            "at": datetime.now(timezone.utc).isoformat(),
            "error": error,
        }
        self._flush()

    def set_meta(self, **kwargs: Any) -> None:
        self._state.setdefault("meta", {}).update(kwargs)
        self._flush()

    def pending(self, item_ids: list[str]) -> list[str]:
        return [i for i in item_ids if not self.is_done(i)]

    def _flush(self) -> None:
        self._state["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.path.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
