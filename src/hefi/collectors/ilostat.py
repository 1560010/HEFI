"""ILOSTAT labour statistics (P0).

Prefer rplumber bulk CSV/CSV.GZ + TOC. SDMX structure works; SDMX data may 403.
TOC: https://rplumber.ilo.org/metadata/toc/indicator?lang=en&format=.csv
Data: https://rplumber.ilo.org/data/indicator?id={ID}&format=csv.gz
No API key.
"""

from __future__ import annotations

import gzip
import io
from pathlib import Path
from typing import Any

import pandas as pd

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.output import Observation, Provenance, utc_now_iso


@register
class ILOSTATCollector(BaseCollector):
    source_id = "ilostat"
    priority = "P0"

    @property
    def bulk_base(self) -> str:
        return str(
            self.source_cfg.get("bulk_base_url", "https://rplumber.ilo.org")
        ).rstrip("/")

    @property
    def toc_url(self) -> str:
        return str(
            self.source_cfg.get(
                "toc_url",
                "https://rplumber.ilo.org/metadata/toc/indicator?lang=en&format=.csv",
            )
        )

    def fetch_toc(self) -> pd.DataFrame:
        text = self.http.get_text(
            self.toc_url,
            cache_key="toc_indicator_en",
            cache_suffix=".csv",
        )
        # Strip UTF-8 BOM if present
        if text.startswith("\ufeff"):
            text = text.lstrip("\ufeff")
        frame = pd.read_csv(io.StringIO(text))
        out = self.raw_dir / "toc_indicator_en.csv"
        frame.to_csv(out, index=False)
        return frame

    def fetch_indicator_bulk(self, indicator_id: str, *, fmt: str = "csv.gz") -> Path:
        """Download one annual indicator file from rplumber bulk API."""
        url = f"{self.bulk_base}/data/indicator"
        params = {"id": indicator_id, "format": fmt}
        suffix = ".csv.gz" if fmt.endswith("gz") else ".csv"
        content = self.http.get_bytes(
            url,
            params=params,
            cache_key=f"bulk:{indicator_id}:{fmt}",
            cache_suffix=suffix,
        )
        out = self.raw_dir / f"{indicator_id}{suffix}"
        out.write_bytes(content)
        return out

    def _read_bulk_file(self, path: Path) -> pd.DataFrame:
        if path.suffix == ".gz" or path.name.endswith(".csv.gz"):
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                return pd.read_csv(fh, low_memory=False)
        return pd.read_csv(path, low_memory=False)

    def frame_to_observations(
        self, frame: pd.DataFrame, *, indicator_id: str, url: str
    ) -> list[dict[str, Any]]:
        """Return observation dicts including sex/classif for downstream filters."""
        download_time = utc_now_iso()
        # Bulk columns observed: ref_area, source, indicator, sex, classif1, time, obs_value, ...
        code_col = "indicator" if "indicator" in frame.columns else None
        out: list[dict[str, Any]] = []
        for data in frame.to_dict(orient="records"):
            value = data.get("obs_value")
            if value is None or (isinstance(value, float) and pd.isna(value)):
                continue
            year_raw = data.get("time")
            year: int | str | None
            try:
                year = int(year_raw)
            except (TypeError, ValueError):
                year = year_raw
            # HEFI window filter when year is numeric
            if isinstance(year, int) and (
                year < self.settings.year_start or year > self.settings.year_end
            ):
                continue
            sex = str(data.get("sex") or "")
            classif1 = str(data.get("classif1") or "")
            classif2 = str(data.get("classif2") or "")
            source_note = str(data.get("source") or "")
            notes_parts = [
                f"{k}={v}"
                for k, v in (
                    ("sex", sex),
                    ("classif1", classif1),
                    ("classif2", classif2),
                    ("source", source_note),
                )
                if v not in ("", "nan", "None")
            ]
            out.append(
                {
                    "source": self.source_id,
                    "indicator_code": str(data.get(code_col) or indicator_id),
                    "geo_code": str(data.get("ref_area") or ""),
                    "geo_name": "",
                    "year": year,
                    "value": value,
                    "unit": "",
                    "definition": "",
                    "freq": "A",
                    "obs_status": str(data.get("obs_status") or ""),
                    "notes": ";".join(notes_parts),
                    "download_time": download_time,
                    "url": url,
                    "sex": sex,
                    "classif1": classif1,
                    "classif2": classif2,
                    "ilo_source_code": source_note,
                }
            )
        return out

    def smoke(self) -> CollectorResult:
        ids = list(
            self.settings.smoke.get("ilostat_indicator_ids")
            or ["EMP_2EMP_SEX_ECO_NB_A"]
        )
        indicator_id = ids[0]
        url = f"{self.bulk_base}/data/indicator?id={indicator_id}&format=csv.gz"
        try:
            # TOC head proves metadata path; keep file for P0 worker.
            toc = self.fetch_toc()
            path = self.fetch_indicator_bulk(indicator_id, fmt="csv.gz")
            frame = self._read_bulk_file(path)
            # Smoke: only keep a few recent years to limit parquet size.
            if "time" in frame.columns:
                frame = frame.copy()
                frame["_year"] = pd.to_numeric(frame["time"], errors="coerce")
                frame = frame[frame["_year"] >= max(self.settings.year_start, self.settings.year_end - 2)]
                frame = frame.drop(columns=["_year"])
            observations = self.frame_to_observations(frame, indicator_id=indicator_id, url=url)
            # Cap smoke rows for local disk comfort
            sample = observations[:5000]
            paths = self.writer.write(
                self.source_id,
                f"smoke_{indicator_id}",
                sample,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code=indicator_id,
                    url=url,
                    year=f"{self.settings.year_start}-{self.settings.year_end}",
                ),
            )
            paths["raw"] = path
            paths["toc"] = self.raw_dir / "toc_indicator_en.csv"
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=(
                    f"ILOSTAT smoke OK for {indicator_id} "
                    f"(toc_rows={len(toc)}, bulk_rows={len(frame)}, written={len(sample)})"
                ),
                artifacts=paths,
                stats={
                    "indicator_id": indicator_id,
                    "toc_rows": int(len(toc)),
                    "bulk_rows_filtered": int(len(frame)),
                    "written": len(sample),
                },
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("ILOSTAT smoke failed")
            return CollectorResult(
                source_id=self.source_id,
                ok=False,
                message=f"ILOSTAT smoke failed: {exc}",
                stats={"indicator_id": indicator_id},
            )

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        if mode == "bulk_selected":
            ids = list(kwargs.get("indicator_ids") or [])
            if not ids:
                return CollectorResult(self.source_id, False, "No ILOSTAT indicator ids provided")
            ckpt = self.checkpoint("bulk_selected")
            written = 0
            per_id: dict[str, Any] = {}
            # Refresh TOC once for provenance / dictionary work.
            try:
                toc = self.fetch_toc()
                toc_rows = int(len(toc))
            except Exception as exc:  # noqa: BLE001
                toc = None
                toc_rows = 0
                self.logger.warning("ILO TOC fetch failed: %s", exc)
            for indicator_id in ids:
                if ckpt.is_done(indicator_id):
                    per_id[indicator_id] = {"status": "skipped_checkpoint"}
                    continue
                try:
                    path = self.fetch_indicator_bulk(indicator_id)
                    frame = self._read_bulk_file(path)
                    url = f"{self.bulk_base}/data/indicator?id={indicator_id}&format=csv.gz"
                    obs = self.frame_to_observations(
                        frame, indicator_id=indicator_id, url=url
                    )
                    paths = self.writer.write(
                        self.source_id,
                        indicator_id,
                        obs,
                        provenance=Provenance(
                            source=self.source_id,
                            indicator_code=indicator_id,
                            url=url,
                            year=f"{self.settings.year_start}-{self.settings.year_end}",
                        ),
                    )
                    ckpt.mark_done(
                        indicator_id,
                        {
                            "rows": len(obs),
                            "raw_bytes": path.stat().st_size,
                            "parquet": str(paths.get("parquet", "")),
                        },
                    )
                    written += len(obs)
                    per_id[indicator_id] = {
                        "status": "ok",
                        "observations": len(obs),
                        "raw_bytes": path.stat().st_size,
                    }
                except Exception as exc:  # noqa: BLE001
                    ckpt.mark_failed(indicator_id, str(exc))
                    per_id[indicator_id] = {"status": "error", "error": str(exc)}
            failed = [i for i, s in per_id.items() if s.get("status") == "error"]
            return CollectorResult(
                source_id=self.source_id,
                ok=len(failed) == 0,
                message=(
                    f"ILOSTAT selected bulk finished ({written} obs; "
                    f"{len(ids) - len(failed)}/{len(ids)} ok; toc_rows={toc_rows})"
                ),
                stats={
                    "written": written,
                    "requested": len(ids),
                    "failed": failed,
                    "per_id": per_id,
                    "toc_rows": toc_rows,
                },
            )
        return CollectorResult(
            source_id=self.source_id,
            ok=False,
            message=(
                "Full ILOSTAT bulk deferred to P0 worker. Prefer annual *_A ids from TOC; "
                "do not rely on SDMX data queries (may 403)."
            ),
        )
