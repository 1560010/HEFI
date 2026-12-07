"""Eurostat Data Browser APIs (P1 stub)."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class EurostatCollector(BaseCollector):
    source_id = "eurostat"
    priority = "P1"

    def smoke(self) -> CollectorResult:
        base = str(
            self.source_cfg.get(
                "base_url", "https://ec.europa.eu/eurostat/api/dissemination"
            )
        ).rstrip("/")
        # Small filtered pull; avoid unfiltered large datasets (HTTP 413).
        url = f"{base}/statistics/1.0/data/ilc_di03"
        try:
            payload = self.http.get_json(
                url,
                params={"lang": "en", "time": "2020"},
                cache_key="smoke:ilc_di03:2020",
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message="Eurostat smoke OK for ilc_di03 time=2020",
                stats={
                    "label": (payload or {}).get("label")
                    if isinstance(payload, dict)
                    else None,
                    "url": url,
                },
            )
        except Exception as exc:  # noqa: BLE001
            return CollectorResult(self.source_id, False, f"Eurostat smoke failed: {exc}")
