"""BIS Statistics SDMX API (P1 stub)."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class BISCollector(BaseCollector):
    source_id = "bis_stats"
    priority = "P1"

    def smoke(self) -> CollectorResult:
        base = str(self.source_cfg.get("base_url", "https://stats.bis.org/api/v2")).rstrip(
            "/"
        )
        url = f"{base}/structure/dataflow/BIS"
        try:
            payload = self.http.get_json(
                url,
                cache_key="structure:dataflow:BIS",
                headers={"Accept": "application/vnd.sdmx.structure+json;version=1.0.0,*/*"},
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message="BIS smoke OK (dataflow structure listed)",
                stats={"keys": list(payload)[:5] if isinstance(payload, dict) else type(payload).__name__},
            )
        except Exception as exc:  # noqa: BLE001
            return CollectorResult(self.source_id, False, f"BIS smoke failed: {exc}")
