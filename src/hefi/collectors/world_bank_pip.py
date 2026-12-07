"""World Bank Poverty and Inequality Platform (P1 stub)."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class WorldBankPIPCollector(BaseCollector):
    source_id = "wb_pip"
    priority = "P1"

    def smoke(self) -> CollectorResult:
        base = str(self.source_cfg.get("base_url", "https://api.worldbank.org/pip/v1"))
        url = f"{base}/pip"
        try:
            payload = self.http.get_json(
                url,
                params={"country": "COL", "year": "2020", "format": "json"},
                cache_key="smoke:COL:2020",
            )
            n = len(payload) if isinstance(payload, list) else 1
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"PIP smoke OK ({n} rows for COL 2020). Prefer is_interpolated=false.",
                stats={"rows": n, "url": url},
            )
        except Exception as exc:  # noqa: BLE001
            return CollectorResult(self.source_id, False, f"PIP smoke failed: {exc}")
