"""World Bank World Development Indicators (P0).

API: https://api.worldbank.org/v2
Bulk: https://databankfiles.worldbank.org/public/ddpext_download/WDI_CSV.zip
Source id for WDI catalog = 2. No API key.
"""

from __future__ import annotations

from typing import Any

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.output import Observation, Provenance, utc_now_iso


@register
class WorldBankWDICollector(BaseCollector):
    source_id = "wb_wdi"
    priority = "P0"

    @property
    def base_url(self) -> str:
        return str(self.source_cfg.get("base_url", "https://api.worldbank.org/v2")).rstrip(
            "/"
        )

    @property
    def bulk_url(self) -> str:
        return str(
            self.source_cfg.get(
                "bulk_url",
                "https://databankfiles.worldbank.org/public/ddpext_download/WDI_CSV.zip",
            )
        )

    def list_indicators(self, *, per_page: int = 1000) -> list[dict[str, Any]]:
        """List WDI indicators (source=2) with pagination."""

        def extract(payload: Any, page: int) -> tuple[list[Any], int | None]:
            if not isinstance(payload, list) or len(payload) < 2:
                return [], 0
            meta, rows = payload[0], payload[1] or []
            pages = int(meta.get("pages") or 1)
            return list(rows), pages

        url = f"{self.base_url}/indicator"
        return list(
            self.http.paginate(
                url,
                params={
                    "source": int(self.source_cfg.get("source_id", 2)),
                    "format": "json",
                    "per_page": per_page,
                },
                extract_page=extract,
                cache_key_prefix="indicator:source=2",
            )
        )

    def fetch_indicator(
        self,
        indicator_code: str,
        *,
        date_start: int | None = None,
        date_end: int | None = None,
        per_page: int = 20000,
    ) -> list[dict[str, Any]]:
        start = date_start if date_start is not None else self.settings.year_start
        end = date_end if date_end is not None else self.settings.year_end
        url = f"{self.base_url}/country/all/indicator/{indicator_code}"

        def extract(payload: Any, page: int) -> tuple[list[Any], int | None]:
            if not isinstance(payload, list) or len(payload) < 2:
                return [], 0
            meta, rows = payload[0], payload[1] or []
            # World Bank returns null page payload when empty.
            if rows is None:
                return [], int(meta.get("pages") or 0)
            return list(rows), int(meta.get("pages") or 1)

        return list(
            self.http.paginate(
                url,
                params={
                    "format": "json",
                    "date": f"{start}:{end}",
                    "per_page": per_page,
                },
                extract_page=extract,
                cache_key_prefix=f"data:{indicator_code}:{start}:{end}",
            )
        )

    def rows_from_api(
        self, indicator_code: str, api_rows: list[dict[str, Any]], *, url: str
    ) -> list[Observation]:
        download_time = utc_now_iso()
        out: list[Observation] = []
        for row in api_rows:
            if row.get("value") is None:
                continue
            indicator = row.get("indicator") or {}
            country = row.get("country") or {}
            out.append(
                Observation(
                    source=self.source_id,
                    indicator_code=indicator_code,
                    geo_code=str(row.get("countryiso3code") or country.get("id") or ""),
                    geo_name=str(country.get("value") or ""),
                    year=int(row["date"]) if str(row.get("date", "")).isdigit() else row.get("date"),
                    value=row.get("value"),
                    unit=str(indicator.get("unit") or ""),
                    definition=str(indicator.get("value") or ""),
                    freq="A",
                    obs_status="",
                    notes="",
                    download_time=download_time,
                    url=url,
                )
            )
        return out

    def smoke(self) -> CollectorResult:
        codes = list(
            self.settings.smoke.get("wb_wdi_indicators")
            or ["FP.CPI.TOTL", "SP.POP.TOTL"]
        )
        # Keep smoke tiny: first indicator, recent years only.
        code = codes[0]
        year_end = self.settings.year_end
        year_start = max(self.settings.year_start, year_end - 2)
        url = (
            f"{self.base_url}/country/all/indicator/{code}"
            f"?date={year_start}:{year_end}&format=json&per_page=20000"
        )
        try:
            api_rows = self.fetch_indicator(code, date_start=year_start, date_end=year_end)
            observations = self.rows_from_api(code, api_rows, url=url)
            # Also persist a small raw JSON page for audit.
            raw_path = self.raw_dir / f"smoke_{code}_{year_start}_{year_end}.json"
            import json

            raw_path.write_text(
                json.dumps(api_rows[:50], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            paths = self.writer.write(
                self.source_id,
                f"smoke_{code.replace('.', '_')}",
                observations,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code=code,
                    unit="",
                    definition="",
                    year=f"{year_start}-{year_end}",
                    url=url,
                ),
            )
            paths["raw"] = raw_path
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"WDI smoke OK for {code} ({len(observations)} non-null obs)",
                artifacts=paths,
                stats={
                    "indicator": code,
                    "years": f"{year_start}:{year_end}",
                    "api_rows": len(api_rows),
                    "observations": len(observations),
                },
            )
        except Exception as exc:  # noqa: BLE001 — surface smoke failures cleanly
            self.logger.exception("WDI smoke failed")
            return CollectorResult(
                source_id=self.source_id,
                ok=False,
                message=f"WDI smoke failed: {exc}",
                stats={"indicator": code},
            )

    def fetch_countries(self) -> list[dict[str, Any]]:
        """Paginate World Bank country/economy list."""

        def extract(payload: Any, page: int) -> tuple[list[Any], int | None]:
            if not isinstance(payload, list) or len(payload) < 2:
                return [], 0
            meta, rows = payload[0], payload[1] or []
            return list(rows or []), int(meta.get("pages") or 1)

        return list(
            self.http.paginate(
                f"{self.base_url}/country",
                params={"format": "json", "per_page": 300},
                extract_page=extract,
                cache_key_prefix="country:all",
            )
        )

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        if mode == "api":
            codes = list(kwargs.get("indicators") or self.settings.smoke.get("wb_wdi_indicators") or [])
            if not codes:
                return CollectorResult(
                    self.source_id, False, "No indicators provided for WDI API collect"
                )
            ckpt = self.checkpoint("api_selected")
            total_obs = 0
            per_code: dict[str, Any] = {}
            for code in codes:
                if ckpt.is_done(code):
                    per_code[code] = {"status": "skipped_checkpoint"}
                    continue
                try:
                    rows = self.fetch_indicator(code)
                    url = (
                        f"{self.base_url}/country/all/indicator/{code}"
                        f"?date={self.settings.year_start}:{self.settings.year_end}&format=json"
                    )
                    obs = self.rows_from_api(code, rows, url=url)
                    paths = self.writer.write(
                        self.source_id,
                        code.replace(".", "_"),
                        obs,
                        provenance=Provenance(
                            source=self.source_id,
                            indicator_code=code,
                            url=url,
                            year=f"{self.settings.year_start}-{self.settings.year_end}",
                        ),
                    )
                    # Keep a compact raw JSON sample (not full dump) for audit.
                    import json

                    sample_path = self.raw_dir / f"{code.replace('.', '_')}_sample.json"
                    sample_path.write_text(
                        json.dumps(rows[:100], ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    ckpt.mark_done(
                        code,
                        {
                            "observations": len(obs),
                            "api_rows": len(rows),
                            "parquet": str(paths.get("parquet", "")),
                        },
                    )
                    total_obs += len(obs)
                    per_code[code] = {
                        "status": "ok",
                        "observations": len(obs),
                        "api_rows": len(rows),
                    }
                except Exception as exc:  # noqa: BLE001
                    ckpt.mark_failed(code, str(exc))
                    per_code[code] = {"status": "error", "error": str(exc)}
            failed = [c for c, s in per_code.items() if s.get("status") == "error"]
            return CollectorResult(
                source_id=self.source_id,
                ok=len(failed) == 0,
                message=(
                    f"WDI API collect finished ({total_obs} obs; "
                    f"{len(codes) - len(failed)}/{len(codes)} ok)"
                ),
                stats={
                    "total_observations": total_obs,
                    "requested": len(codes),
                    "failed": failed,
                    "per_code": per_code,
                },
            )
        if mode == "bulk":
            return CollectorResult(
                source_id=self.source_id,
                ok=False,
                message=(
                    "Full WDI_CSV.zip bulk (~282MB) deferred to P0 download worker. "
                    f"URL: {self.bulk_url}"
                ),
                stats={"bulk_url": self.bulk_url},
            )
        return super().collect(**kwargs)
