"""FAOSTAT (P2 stub) — prefer bulk ZIPs; services API may need bearer."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class FAOSTATCollector(BaseCollector):
    source_id = "faostat"
    priority = "P2"

    def smoke(self) -> CollectorResult:
        base = str(
            self.source_cfg.get(
                "bulk_base_url", "https://bulks-faostat.fao.org/production"
            )
        ).rstrip("/")
        url = f"{base}/datasets_E.json"
        try:
            payload = self.http.get_json(url, cache_key="datasets_E")
            n = len(payload) if isinstance(payload, list) else 0
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"FAOSTAT smoke OK ({n} dataset entries in datasets_E.json)",
                stats={"datasets": n},
            )
        except Exception as exc:  # noqa: BLE001
            return CollectorResult(self.source_id, False, f"FAOSTAT smoke failed: {exc}")
