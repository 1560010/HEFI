"""Base collector interface."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hefi.config import Settings
from hefi.utils.cache import FileCache
from hefi.utils.checkpoint import CheckpointStore
from hefi.utils.http import HttpClient
from hefi.utils.output import ObservationWriter
from hefi.utils.rate_limit import RateLimiter

logger = logging.getLogger(__name__)


@dataclass
class CollectorResult:
    source_id: str
    ok: bool
    message: str
    artifacts: dict[str, Path] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)


class BaseCollector(ABC):
    """One collector package per official data source."""

    source_id: str = "base"
    priority: str = "P?"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.source_cfg: dict[str, Any] = dict(
            settings.sources.get(self.source_id, {})
        )
        rps = float(
            settings.rate_limits.get(
                self.source_id, settings.rate_limits.get("default", 1.0)
            )
        )
        self.cache = FileCache(settings.source_cache_dir(self.source_id))
        self.rate_limiter = RateLimiter(rps)
        self.http = HttpClient(
            timeout_seconds=settings.timeout_seconds,
            max_retries=settings.max_retries,
            backoff_base_seconds=settings.backoff_base_seconds,
            user_agent=settings.user_agent,
            rate_limiter=self.rate_limiter,
            cache=self.cache,
            source_id=self.source_id,
        )
        self.writer = ObservationWriter(
            parquet_dir=settings.parquet_dir,
            duckdb_path=settings.duckdb_path,
            staged_dir=settings.staged_dir,
        )
        self.raw_dir = settings.source_raw_dir(self.source_id)
        self.logger = logging.getLogger(f"hefi.collectors.{self.source_id}")

    def checkpoint(self, job_name: str) -> CheckpointStore:
        return CheckpointStore(self.settings.checkpoint_dir, f"{self.source_id}:{job_name}")

    def close(self) -> None:
        self.http.close()

    @abstractmethod
    def smoke(self) -> CollectorResult:
        """Small live pull proving connectivity (not full bulk)."""

    def collect(self, **kwargs: Any) -> CollectorResult:
        """Full or selective collect. Default delegates to smoke for stubs."""
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        raise NotImplementedError(
            f"{self.source_id}: full collect not implemented in Phase 1 scaffold "
            f"(kwargs={kwargs!r})"
        )
