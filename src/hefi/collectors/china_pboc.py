"""PBOC statistics (P2 stub) — HTML/XLS catalogs only."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class ChinaPBOCCollector(BaseCollector):
    source_id = "china_pboc"
    priority = "P2"

    def smoke(self) -> CollectorResult:
        return CollectorResult(
            source_id=self.source_id,
            ok=True,
            message="PBOC stub only. Manual/HTML+XLS catalog scrape deferred.",
            stats={"implemented": False},
        )
