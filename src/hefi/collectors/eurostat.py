"""Eurostat Data Browser APIs (P1).

HEFI enrichment: ilc_di03 (mean/median income), optional HICP / SES hourly.
Avoid unfiltered pulls that return HTTP 413.
"""

from __future__ import annotations

import json
from typing import Any

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.geo import iso2_to_iso3
from hefi.utils.output import Observation, Provenance, utc_now_iso

DEFAULT_DATASETS: tuple[str, ...] = (
    "ilc_di03",  # mean and median income by age and sex
    "prc_hicp_aind",  # HICP annual rate/index
)


@register
class EurostatCollector(BaseCollector):
    source_id = "eurostat"
    priority = "P1"

    @property
    def base_url(self) -> str:
        return str(
            self.source_cfg.get(
                "base_url", "https://ec.europa.eu/eurostat/api/dissemination"
            )
        ).rstrip("/")

    def dataset_url(self, dataset: str) -> str:
        return f"{self.base_url}/statistics/1.0/data/{dataset}"

    def fetch_dataset(
        self, dataset: str, *, params: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], str]:
        url = self.dataset_url(dataset)
        query = {"lang": "en", **(params or {})}
        payload = self.http.get_json(
            url,
            params=query,
            cache_key=f"dataset:{dataset}:{sorted(query.items())}",
        )
        if not isinstance(payload, dict):
            raise RuntimeError(f"Unexpected Eurostat payload for {dataset}")
        raw_path = self.raw_dir / f"{dataset}.json"
        raw_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload, url

    def observations_from_json(
        self,
        dataset: str,
        payload: dict[str, Any],
        *,
        url: str,
        prefer_filters: dict[str, set[str]] | None = None,
    ) -> list[Observation]:
        """Convert Eurostat statistics API JSON to Observation rows."""
        dims = payload.get("dimension") or {}
        ids: list[str] = list(payload.get("id") or [])
        sizes: list[int] = list(payload.get("size") or [])
        values: dict[str, Any] = payload.get("value") or {}
        download_time = utc_now_iso()
        geo_csv = self.settings.deliverables_dir / "geography.csv"
        label = str(payload.get("label") or dataset)

        # Precompute category index → code/label for each dimension.
        dim_cats: list[list[tuple[str, str]]] = []
        for dim_id in ids:
            dim = dims.get(dim_id) or {}
            cat = (dim.get("category") or {})
            index_map = cat.get("index") or {}
            labels = cat.get("label") or {}
            # index_map: code -> position
            size = len(index_map) if index_map else 0
            ordered: list[tuple[str, str]] = [("", "")] * size
            for code, pos in index_map.items():
                ordered[int(pos)] = (str(code), str(labels.get(code, code)))
            dim_cats.append(ordered)

        # Strides for unraveling flat index.
        strides: list[int] = [1] * len(sizes)
        for i in range(len(sizes) - 2, -1, -1):
            strides[i] = strides[i + 1] * sizes[i + 1]

        out: list[Observation] = []
        for flat_key, raw_val in values.items():
            try:
                flat = int(flat_key)
                value = float(raw_val)
            except (TypeError, ValueError):
                continue
            coords: dict[str, str] = {}
            labels_map: dict[str, str] = {}
            rem = flat
            for i, dim_id in enumerate(ids):
                idx = rem // strides[i]
                rem = rem % strides[i]
                if idx >= len(dim_cats[i]):
                    break
                code, lab = dim_cats[i][idx]
                coords[dim_id] = code
                labels_map[dim_id] = lab

            # Optional prefer filters (e.g. sex=T, age=TOTAL).
            if prefer_filters:
                skip = False
                for dim_id, allowed in prefer_filters.items():
                    if dim_id in coords and coords[dim_id] not in allowed:
                        skip = True
                        break
                if skip:
                    continue

            time_code = coords.get("time") or coords.get("TIME") or ""
            try:
                year = int(str(time_code)[:4])
            except ValueError:
                continue
            if year < self.settings.year_start or year > self.settings.year_end:
                continue

            geo_raw = coords.get("geo") or ""
            iso3 = iso2_to_iso3(geo_raw, geo_csv) or geo_raw
            # Skip EU aggregates that are not countries (still keep as notes if length>2).
            unit = coords.get("unit") or ""
            sex = coords.get("sex") or ""
            age = coords.get("age") or ""
            statinfo = coords.get("statinfo") or ""
            indicator = dataset
            if statinfo:
                indicator = f"{dataset}:{statinfo}"
            notes = ";".join(
                f"{k}={v}" for k, v in coords.items() if k not in {"geo", "time"}
            )
            out.append(
                Observation(
                    source=self.source_id,
                    indicator_code=indicator,
                    geo_code=iso3,
                    geo_name=labels_map.get("geo", geo_raw),
                    year=year,
                    value=value,
                    unit=unit,
                    definition=label,
                    freq=coords.get("freq") or "A",
                    obs_status="",
                    notes=notes or f"sex={sex};age={age}",
                    download_time=download_time,
                    url=url,
                )
            )
        return out

    def smoke(self) -> CollectorResult:
        dataset = "ilc_di03"
        try:
            # Filtered smoke to stay small.
            payload, url = self.fetch_dataset(
                dataset, params={"time": "2020", "sex": "T", "age": "TOTAL"}
            )
            obs = self.observations_from_json(dataset, payload, url=url)
            paths = self.writer.write(
                self.source_id,
                f"smoke_{dataset}_2020",
                obs,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code=dataset,
                    url=url,
                    year="2020",
                ),
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"Eurostat smoke OK for {dataset} ({len(obs)} obs)",
                artifacts=paths,
                stats={"observations": len(obs), "label": payload.get("label")},
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("Eurostat smoke failed")
            return CollectorResult(
                self.source_id, False, f"Eurostat smoke failed: {exc}"
            )

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        if mode in {"hefi", "selected", "full"}:
            datasets = list(kwargs.get("datasets") or DEFAULT_DATASETS)
            # Prefer totals for income means/medians to keep size usable.
            prefer = kwargs.get("prefer_filters")
            if prefer is None:
                prefer = {
                    "ilc_di03": {"sex": {"T"}, "age": {"TOTAL"}},
                }
            per: dict[str, Any] = {}
            artifacts: dict[str, Any] = {}
            for ds in datasets:
                try:
                    payload, url = self.fetch_dataset(ds)
                    filters = prefer.get(ds) if isinstance(prefer, dict) else None
                    obs = self.observations_from_json(
                        ds, payload, url=url, prefer_filters=filters
                    )
                    paths = self.writer.write(
                        self.source_id,
                        ds,
                        obs,
                        provenance=Provenance(
                            source=self.source_id,
                            indicator_code=ds,
                            definition=str(payload.get("label") or ds),
                            url=url,
                            year=f"{self.settings.year_start}-{self.settings.year_end}",
                        ),
                    )
                    artifacts[f"{ds}_parquet"] = paths.get("parquet")
                    per[ds] = {
                        "status": "ok",
                        "observations": len(obs),
                        "raw_values": len(payload.get("value") or {}),
                        "url": url,
                    }
                except Exception as exc:  # noqa: BLE001
                    per[ds] = {"status": "error", "error": str(exc)}
            failed = [k for k, v in per.items() if v.get("status") == "error"]
            return CollectorResult(
                source_id=self.source_id,
                ok=len(failed) == 0,
                message=f"Eurostat collect finished (failed={failed or 'none'})",
                artifacts={k: v for k, v in artifacts.items() if v is not None},
                stats={"per_dataset": per, "failed": failed},
            )
        return super().collect(**kwargs)
