"""UN SDG Global Database API (P1 stub)."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class UNSDGCollector(BaseCollector):
    source_id = "un_sdg"
    priority = "P1"

    def smoke(self) -> CollectorResult:
        base = str(
            self.source_cfg.get("base_url", "https://unstats.un.org/SDGAPI/v1")
        ).rstrip("/")
        url = f"{base}/sdg/Indicator/List"
        try:
            payload = self.http.get_json(url, cache_key="Indicator_List")
            n = len(payload) if isinstance(payload, list) else 0
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"UN SDG smoke OK ({n} indicators listed)",
                stats={"indicators": n},
            )
        except Exception as exc:  # noqa: BLE001
            return CollectorResult(self.source_id, False, f"UN SDG smoke failed: {exc}")
