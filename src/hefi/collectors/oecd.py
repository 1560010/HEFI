"""OECD Data Explorer SDMX API (P0).

Base: https://sdmx.oecd.org/public/rest
Hard limit: 60 data downloads / hour — cache aggressively.
No API key.
"""

from __future__ import annotations

import io
from typing import Any

import pandas as pd

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.output import Observation, Provenance, utc_now_iso


@register
class OECDCollector(BaseCollector):
    source_id = "oecd_de"
    priority = "P0"

    @property
    def base_url(self) -> str:
        return str(
            self.source_cfg.get("base_url", "https://sdmx.oecd.org/public/rest")
        ).rstrip("/")

    def list_dataflows(self) -> bytes:
        """Download structure listing (counts against structure quota, not data)."""
        url = str(
            self.source_cfg.get("dataflow_url", f"{self.base_url}/dataflow/all")
        )
        content = self.http.get_bytes(
            url,
            cache_key="dataflow_all",
            cache_suffix=".bin",
            headers={"Accept": "application/vnd.sdmx.structure+xml;version=2.1.0,*/*"},
        )
        out = self.raw_dir / "dataflow_all.xml"
        # Response may be JSON or XML depending on Accept negotiation; store raw.
        if content[:1] == b"{":
            out = self.raw_dir / "dataflow_all.json"
        out.write_bytes(content)
        return content

    def build_data_url(
        self,
        agency: str,
        dataflow: str,
        key: str,
        *,
        version: str = "1.0",
        start_period: str | None = None,
        end_period: str | None = None,
    ) -> str:
        flow = f"{agency},{dataflow},{version}" if version else f"{agency},{dataflow}"
        url = f"{self.base_url}/data/{flow}/{key}"
        params = [
            "dimensionAtObservation=AllDimensions",
            "format=csvfilewithlabels",
        ]
        if start_period:
            params.append(f"startPeriod={start_period}")
        if end_period:
            params.append(f"endPeriod={end_period}")
        return url + "?" + "&".join(params)

    def fetch_data_csv(
        self,
        agency: str,
        dataflow: str,
        key: str,
        *,
        version: str = "1.0",
        start_period: str | None = None,
        end_period: str | None = None,
    ) -> tuple[str, str]:
        """Fetch one SDMX CSV data query. Uses cache to respect 60/hour limit."""
        url = self.build_data_url(
            agency,
            dataflow,
            key,
            version=version,
            start_period=start_period,
            end_period=end_period,
        )
        cache_key = f"data:{agency}:{dataflow}:{version}:{key}:{start_period}:{end_period}"
        text = self.http.get_text(
            url,
            cache_key=cache_key,
            cache_suffix=".csv",
            use_cache=True,
        )
        safe_flow = dataflow.replace("@", "_").replace(".", "_")
        safe_key = key.replace(".", "-").replace("/", "-").strip("-") or "all"
        raw_path = self.raw_dir / f"{safe_flow}_{safe_key}.csv"
        raw_path.write_text(text, encoding="utf-8")
        return text, url

    def csv_to_observations(
        self, text: str, *, indicator_code: str, url: str
    ) -> list[Observation]:
        frame = pd.read_csv(io.StringIO(text))
        download_time = utc_now_iso()
        out: list[Observation] = []
        for _, row in frame.iterrows():
            value = row.get("OBS_VALUE")
            if pd.isna(value):
                continue
            year_raw = row.get("TIME_PERIOD")
            try:
                year = int(str(year_raw)[:4])
            except (TypeError, ValueError):
                year = year_raw
            if isinstance(year, int) and (
                year < self.settings.year_start or year > self.settings.year_end
            ):
                continue
            unit = str(row.get("UNIT_MEASURE") or row.get("Unit of measure") or "")
            out.append(
                Observation(
                    source=self.source_id,
                    indicator_code=indicator_code,
                    geo_code=str(row.get("REF_AREA") or ""),
                    geo_name=str(row.get("Reference area") or ""),
                    year=year,
                    value=value,
                    unit=unit,
                    definition=str(row.get("STRUCTURE_NAME") or ""),
                    freq=str(row.get("PAY_PERIOD") or row.get("FREQ") or "A"),
                    obs_status=str(row.get("OBS_STATUS") or ""),
                    notes="",
                    download_time=download_time,
                    url=url,
                )
            )
        return out

    def smoke(self) -> CollectorResult:
        queries = list(self.settings.smoke.get("oecd_queries") or [])
        if not queries:
            queries = [
                {
                    "agency": "OECD.ELS.SAE",
                    "dataflow": "DSD_EARNINGS@AV_AN_WAGE",
                    "version": "1.0",
                    "key": "AUS.WG.USD_PPP.A.Q.MEAN._Z",
                    "start_period": "2020",
                    "end_period": "2022",
                }
            ]
        q = queries[0]
        try:
            text, url = self.fetch_data_csv(
                q["agency"],
                q["dataflow"],
                q["key"],
                version=str(q.get("version", "1.0")),
                start_period=q.get("start_period"),
                end_period=q.get("end_period"),
            )
            indicator_code = str(q["dataflow"])
            observations = self.csv_to_observations(
                text, indicator_code=indicator_code, url=url
            )
            paths = self.writer.write(
                self.source_id,
                "smoke_AV_AN_WAGE_AUS",
                observations,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code=indicator_code,
                    url=url,
                    year=f"{q.get('start_period')}-{q.get('end_period')}",
                ),
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=(
                    f"OECD smoke OK for {indicator_code} key={q['key']} "
                    f"({len(observations)} obs). Cache enabled; respect 60/hour."
                ),
                artifacts=paths,
                stats={"observations": len(observations), "query": q},
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("OECD smoke failed")
            return CollectorResult(
                source_id=self.source_id,
                ok=False,
                message=f"OECD smoke failed: {exc}",
                stats={"query": q},
            )

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        if mode == "list_dataflows":
            try:
                content = self.list_dataflows()
                return CollectorResult(
                    source_id=self.source_id,
                    ok=True,
                    message=f"OECD dataflow listing cached ({len(content)} bytes)",
                    stats={"bytes": len(content)},
                )
            except Exception as exc:  # noqa: BLE001
                return CollectorResult(self.source_id, False, str(exc))
        if mode == "selected":
            queries = list(kwargs.get("queries") or [])
            if not queries:
                return CollectorResult(
                    self.source_id, False, "No OECD queries provided for selected mode"
                )
            ckpt = self.checkpoint("selected_queries")
            total_obs = 0
            results: list[dict[str, Any]] = []
            for q in queries:
                item_id = (
                    f"{q.get('agency')}|{q.get('dataflow')}|{q.get('version', '1.0')}|"
                    f"{q.get('key')}|{q.get('start_period')}|{q.get('end_period')}"
                )
                if ckpt.is_done(item_id):
                    results.append({"id": item_id, "status": "skipped_checkpoint"})
                    continue
                try:
                    text, url = self.fetch_data_csv(
                        q["agency"],
                        q["dataflow"],
                        q["key"],
                        version=str(q.get("version", "1.0")),
                        start_period=q.get("start_period"),
                        end_period=q.get("end_period"),
                    )
                    indicator_code = str(q["dataflow"])
                    observations = self.csv_to_observations(
                        text, indicator_code=indicator_code, url=url
                    )
                    dataset = (
                        indicator_code.replace("@", "_").replace(".", "_")
                        + "_"
                        + str(q.get("label") or q.get("key") or "query").replace(".", "-")
                    )
                    self.writer.write(
                        self.source_id,
                        dataset[:120],
                        observations,
                        provenance=Provenance(
                            source=self.source_id,
                            indicator_code=indicator_code,
                            url=url,
                            year=f"{q.get('start_period')}-{q.get('end_period')}",
                        ),
                    )
                    ckpt.mark_done(item_id, {"observations": len(observations)})
                    total_obs += len(observations)
                    results.append(
                        {
                            "id": item_id,
                            "status": "ok",
                            "observations": len(observations),
                            "url": url,
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    ckpt.mark_failed(item_id, str(exc))
                    results.append({"id": item_id, "status": "error", "error": str(exc)})
            ok = any(r.get("status") == "ok" for r in results) or all(
                r.get("status") == "skipped_checkpoint" for r in results
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=ok,
                message=(
                    f"OECD selected collect finished ({total_obs} new obs; "
                    f"{len(results)} queries). Respect 60 data downloads/hour."
                ),
                stats={"total_observations": total_obs, "results": results},
            )
        return CollectorResult(
            source_id=self.source_id,
            ok=False,
            message=(
                "Unknown OECD mode. Use smoke|list_dataflows|selected. "
                "Max 60 data downloads/hour; cache every response."
            ),
        )
