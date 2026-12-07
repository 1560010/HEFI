"""China NBS data portal (P2 stub) — undocumented JSON; fragile."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class ChinaNBSCollector(BaseCollector):
    source_id = "china_nbs"
    priority = "P2"

    def smoke(self) -> CollectorResult:
        return CollectorResult(
            source_id=self.source_id,
            ok=True,
            message=(
                "NBS stub only. Undocumented endpoints under data.stats.gov.cn; "
                "require Referer; UUID catalogs change. Implement after P0/P1."
            ),
            stats={"implemented": False},
        )
