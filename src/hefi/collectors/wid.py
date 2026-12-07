"""World Inequality Database (P1 stub). Prefer HTTP bulk; HTTPS SSL may fail."""

from __future__ import annotations

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult


@register
class WIDCollector(BaseCollector):
    source_id = "wid"
    priority = "P1"

    def smoke(self) -> CollectorResult:
        base = str(
            self.source_cfg.get("bulk_base_url", "http://data.wid.world/bulk_download")
        ).rstrip("/")
        url = f"{base}/WID_countries.csv"
        try:
            text = self.http.get_text(url, cache_key="WID_countries", cache_suffix=".csv")
            lines = [ln for ln in text.splitlines() if ln.strip()]
            path = self.raw_dir / "WID_countries.csv"
            path.write_text(text, encoding="utf-8")
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"WID smoke OK ({len(lines)-1} countries). Use HTTP if HTTPS SSL fails.",
                artifacts={"raw": path},
                stats={"rows": max(0, len(lines) - 1)},
            )
        except Exception as exc:  # noqa: BLE001
            return CollectorResult(self.source_id, False, f"WID smoke failed: {exc}")
