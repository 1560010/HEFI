"""UN SDG Global Database API (P1).

Primary HEFI series: SL_DOM_TSPDCW (unpaid care time) — sparse; preserve missings.
"""

from __future__ import annotations

import json
from typing import Any

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.output import Observation, Provenance, utc_now_iso

DEFAULT_SERIES: tuple[str, ...] = (
    "SL_DOM_TSPDCW",  # unpaid care work share of time
    "SL_DOM_TSPDDC",  # unpaid domestic chores
    "SL_DOM_TSPD",  # unpaid domestic chores and care
)


@register
class UNSDGCollector(BaseCollector):
    source_id = "un_sdg"
    priority = "P1"

    @property
    def base_url(self) -> str:
        return str(
            self.source_cfg.get("base_url", "https://unstats.un.org/SDGAPI/v1")
        ).rstrip("/")

    def fetch_series_pages(
        self, series_code: str, *, page_size: int = 500
    ) -> tuple[list[dict[str, Any]], str]:
        url = f"{self.base_url}/sdg/Series/Data"
        page = 1
        all_rows: list[dict[str, Any]] = []
        total_pages = None
        while True:
            payload = self.http.get_json(
                url,
                params={
                    "seriesCode": series_code,
                    "page": page,
                    "pageSize": page_size,
                },
                cache_key=f"series:{series_code}:page={page}:size={page_size}",
            )
            if not isinstance(payload, dict):
                raise RuntimeError(f"Unexpected UNSDG payload for {series_code}")
            rows = list(payload.get("data") or [])
            all_rows.extend(rows)
            total_pages = int(payload.get("totalPages") or 1)
            if page >= total_pages or not rows:
                break
            page += 1
        raw_path = self.raw_dir / f"{series_code}.json"
        raw_path.write_text(
            json.dumps(
                {
                    "seriesCode": series_code,
                    "n": len(all_rows),
                    "sample": all_rows[:20],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return all_rows, f"{url}?seriesCode={series_code}"

    def rows_from_series(
        self, series_code: str, records: list[dict[str, Any]], *, url: str
    ) -> list[Observation]:
        download_time = utc_now_iso()
        out: list[Observation] = []
        for rec in records:
            try:
                year = int(float(rec.get("timePeriodStart")))
            except (TypeError, ValueError):
                continue
            if year < self.settings.year_start or year > self.settings.year_end:
                continue
            raw_val = rec.get("value")
            if raw_val is None or raw_val == "":
                continue
            try:
                value = float(raw_val)
            except (TypeError, ValueError):
                continue
            dims = rec.get("dimensions") or {}
            attrs = rec.get("attributes") or {}
            geo_code = str(rec.get("geoAreaCode") or "")
            geo_name = str(rec.get("geoAreaName") or "")
            sex = dims.get("Sex") or dims.get("sex") or ""
            age = dims.get("Age") or dims.get("age") or ""
            location = dims.get("Location") or dims.get("location") or ""
            out.append(
                Observation(
                    source=self.source_id,
                    indicator_code=series_code,
                    geo_code=geo_code,  # M49 numeric; ISO3 mapping deferred
                    geo_name=geo_name,
                    year=year,
                    value=value,
                    unit="percent",
                    definition=str(
                        rec.get("seriesDescription")
                        or f"UNSDG series {series_code}"
                    ),
                    freq="A",
                    obs_status=str(rec.get("valueType") or ""),
                    notes=(
                        f"m49={geo_code};sex={sex};age={age};location={location};"
                        f"nature={attrs.get('Nature') or attrs.get('nature') or ''};"
                        "sparse_unpaid_care_preserve_missing"
                    ),
                    download_time=download_time,
                    url=url,
                )
            )
        return out

    def smoke(self) -> CollectorResult:
        try:
            payload = self.http.get_json(
                f"{self.base_url}/sdg/Indicator/List",
                cache_key="Indicator_List",
            )
            n = len(payload) if isinstance(payload, list) else 0
            series_code = "SL_DOM_TSPDCW"
            rows, url = self.fetch_series_pages(series_code, page_size=100)
            # Smoke writes first page-equivalent filtered obs only if small; write all.
            obs = self.rows_from_series(series_code, rows[:200], url=url)
            paths = self.writer.write(
                self.source_id,
                f"smoke_{series_code}",
                obs,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code=series_code,
                    url=url,
                ),
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=(
                    f"UN SDG smoke OK ({n} indicators; "
                    f"{series_code} sample {len(obs)} obs / {len(rows)} rows)"
                ),
                artifacts=paths,
                stats={"indicators": n, "series_rows": len(rows), "observations": len(obs)},
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("UN SDG smoke failed")
            return CollectorResult(self.source_id, False, f"UN SDG smoke failed: {exc}")

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        if mode in {"hefi", "selected", "full"}:
            series_list = list(kwargs.get("series") or DEFAULT_SERIES)
            per: dict[str, Any] = {}
            artifacts: dict[str, Any] = {}
            for code in series_list:
                try:
                    rows, url = self.fetch_series_pages(code)
                    obs = self.rows_from_series(code, rows, url=url)
                    paths = self.writer.write(
                        self.source_id,
                        code,
                        obs,
                        provenance=Provenance(
                            source=self.source_id,
                            indicator_code=code,
                            definition=f"UNSDG {code}",
                            url=url,
                            year=f"{self.settings.year_start}-{self.settings.year_end}",
                        ),
                    )
                    artifacts[f"{code}_parquet"] = paths.get("parquet")
                    per[code] = {
                        "status": "ok",
                        "api_rows": len(rows),
                        "observations": len(obs),
                        "geos": len({o.geo_code for o in obs}),
                        "url": url,
                    }
                except Exception as exc:  # noqa: BLE001
                    per[code] = {"status": "error", "error": str(exc)}
            failed = [k for k, v in per.items() if v.get("status") == "error"]
            return CollectorResult(
                source_id=self.source_id,
                ok=len(failed) == 0,
                message=f"UN SDG collect finished (failed={failed or 'none'})",
                artifacts={k: v for k, v in artifacts.items() if v is not None},
                stats={"per_series": per, "failed": failed},
            )
        return super().collect(**kwargs)
