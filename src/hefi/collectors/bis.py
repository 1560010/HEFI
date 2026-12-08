"""BIS Statistics SDMX API (P1).

Primary: WS_DSR (household debt service ratios).
Auxiliary: WS_CREDIT_GAP, WS_TC — never use debt stock as DSR.
"""

from __future__ import annotations

import io
from typing import Any

import pandas as pd

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.geo import iso2_to_iso3
from hefi.utils.output import Observation, Provenance, utc_now_iso

# HEFI Full D3: household DSR only as debt-service measure.
DSR_HOUSEHOLD = "H"
# Documented auxiliaries (credit gap / total credit) — stock ≠ service.
AUX_DATAFLOWS = ("WS_CREDIT_GAP", "WS_TC")


@register
class BISCollector(BaseCollector):
    source_id = "bis_stats"
    priority = "P1"

    @property
    def base_url(self) -> str:
        return str(self.source_cfg.get("base_url", "https://stats.bis.org/api/v2")).rstrip(
            "/"
        )

    def dataflow_csv_url(self, dataflow: str, version: str = "") -> str:
        # Empty / missing version + trailing path works; `all` key often 404s.
        ver = version.strip("/")
        if ver:
            return f"{self.base_url}/data/dataflow/BIS/{dataflow}/{ver}/?format=csv"
        return f"{self.base_url}/data/dataflow/BIS/{dataflow}/?format=csv"

    def fetch_dataflow_csv(self, dataflow: str) -> tuple[str, str]:
        url = self.dataflow_csv_url(dataflow)
        text = self.http.get_text(
            url,
            cache_key=f"dataflow:{dataflow}",
            cache_suffix=".csv",
        )
        raw_path = self.raw_dir / f"{dataflow}.csv"
        raw_path.write_text(text, encoding="utf-8")
        return text, url

    def _year_from_period(self, period: str) -> int | None:
        if not period:
            return None
        # Quarterly e.g. 2020-Q1 or annual 2020
        head = str(period).split("-")[0]
        try:
            return int(head)
        except ValueError:
            return None

    def _frame_years(self, frame: pd.DataFrame) -> pd.Series:
        periods = frame.get("TIME_PERIOD", pd.Series(dtype=str)).astype(str)
        years = periods.str.split("-").str[0]
        return pd.to_numeric(years, errors="coerce")

    def rows_from_dsr(self, text: str, *, url: str) -> list[Observation]:
        """Parse WS_DSR; keep household borrowers (H) for HEFI debt-service."""
        frame = pd.read_csv(io.StringIO(text))
        download_time = utc_now_iso()
        geo_csv = self.settings.deliverables_dir / "geography.csv"
        if "DSR_BORROWERS" in frame.columns:
            frame = frame[frame["DSR_BORROWERS"].astype(str) == DSR_HOUSEHOLD]
        years = self._frame_years(frame)
        frame = frame.assign(hefi_year=years)
        frame = frame[
            frame["hefi_year"].notna()
            & (frame["hefi_year"] >= self.settings.year_start)
            & (frame["hefi_year"] <= self.settings.year_end)
            & frame["OBS_VALUE"].notna()
        ]
        area_col = "BORROWERS_CTY" if "BORROWERS_CTY" in frame.columns else "REF_AREA"
        out: list[Observation] = []
        # Use to_dict to avoid itertuples renaming underscore columns.
        for row in frame.to_dict(orient="records"):
            alpha2 = str(row.get(area_col) or "").strip().upper()
            iso3 = iso2_to_iso3(alpha2, geo_csv) or alpha2
            out.append(
                Observation(
                    source=self.source_id,
                    indicator_code="WS_DSR:H",
                    geo_code=iso3,
                    geo_name=str(row.get("TITLE_TS") or ""),
                    year=int(row["hefi_year"]),
                    value=float(row["OBS_VALUE"]),
                    unit=str(row.get("UNIT_MEASURE") or "percent"),
                    definition=(
                        "BIS debt service ratio — household sector "
                        "(interest + amortisation / income). NOT credit stock."
                    ),
                    freq=str(row.get("FREQ") or "Q"),
                    obs_status=str(row.get("OBS_STATUS") or ""),
                    notes=(
                        f"bis_alpha2={alpha2};period={row.get('TIME_PERIOD')};"
                        f"borrowers={DSR_HOUSEHOLD};role=debt_service_NOT_stock"
                    ),
                    download_time=download_time,
                    url=url,
                )
            )
        return out

    def rows_from_aux(
        self, dataflow: str, text: str, *, url: str
    ) -> list[Observation]:
        frame = pd.read_csv(io.StringIO(text))
        download_time = utc_now_iso()
        geo_csv = self.settings.deliverables_dir / "geography.csv"
        area_col = "BORROWERS_CTY" if "BORROWERS_CTY" in frame.columns else "REF_AREA"
        borrower_col = "TC_BORROWERS" if "TC_BORROWERS" in frame.columns else None
        if borrower_col:
            frame = frame[frame[borrower_col].astype(str).isin(["H", "P"])]
        years = self._frame_years(frame)
        frame = frame.assign(hefi_year=years)
        frame = frame[
            frame["hefi_year"].notna()
            & (frame["hefi_year"] >= self.settings.year_start)
            & (frame["hefi_year"] <= self.settings.year_end)
            & frame["OBS_VALUE"].notna()
        ]
        # Credit gap / TC can be huge — keep annual snapshots (Q4) to bound size.
        if "TIME_PERIOD" in frame.columns:
            tp = frame["TIME_PERIOD"].astype(str)
            annualish = tp.str.endswith("Q4") | ~tp.str.contains("Q", na=False)
            if annualish.any():
                frame = frame[annualish]
        role = (
            "credit_gap_auxiliary"
            if dataflow == "WS_CREDIT_GAP"
            else "total_credit_STOCK_not_DSR"
        )
        out: list[Observation] = []
        for row in frame.to_dict(orient="records"):
            borrower = str(row.get(borrower_col) or "") if borrower_col else ""
            alpha2 = str(row.get(area_col) or "").strip().upper()
            iso3 = iso2_to_iso3(alpha2, geo_csv) or alpha2
            indicator = f"{dataflow}:{borrower}" if borrower else dataflow
            out.append(
                Observation(
                    source=self.source_id,
                    indicator_code=indicator,
                    geo_code=iso3,
                    geo_name=str(row.get("TITLE_TS") or ""),
                    year=int(row["hefi_year"]),
                    value=float(row["OBS_VALUE"]),
                    unit=str(row.get("UNIT_MEASURE") or ""),
                    definition=f"BIS {dataflow} auxiliary series ({role})",
                    freq=str(row.get("FREQ") or "Q"),
                    obs_status=str(row.get("OBS_STATUS") or ""),
                    notes=(
                        f"bis_alpha2={alpha2};period={row.get('TIME_PERIOD')};"
                        f"borrowers={borrower};role={role};FORBIDDEN_as_debt_service"
                    ),
                    download_time=download_time,
                    url=url,
                )
            )
        return out

    def smoke(self) -> CollectorResult:
        try:
            text, url = self.fetch_dataflow_csv("WS_DSR")
            obs = self.rows_from_dsr(text, url=url)
            # Smoke: keep a few recent years only in written sample if huge —
            # full series still small (~2k household rows).
            paths = self.writer.write(
                self.source_id,
                "WS_DSR_H",
                obs,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code="WS_DSR:H",
                    definition="Household debt service ratios",
                    url=url,
                    year=f"{self.settings.year_start}-{self.settings.year_end}",
                ),
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"BIS smoke OK — WS_DSR household ({len(obs)} obs)",
                artifacts=paths,
                stats={"observations": len(obs), "url": url},
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("BIS smoke failed")
            return CollectorResult(self.source_id, False, f"BIS smoke failed: {exc}")

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        if mode in {"hefi", "selected", "full"}:
            include_aux = bool(kwargs.get("include_aux", True))
            per: dict[str, Any] = {}
            artifacts: dict[str, Any] = {}
            # 1) DSR household — required
            try:
                text, url = self.fetch_dataflow_csv("WS_DSR")
                obs = self.rows_from_dsr(text, url=url)
                paths = self.writer.write(
                    self.source_id,
                    "WS_DSR_H",
                    obs,
                    provenance=Provenance(
                        source=self.source_id,
                        indicator_code="WS_DSR:H",
                        definition="Household debt service ratios",
                        url=url,
                        year=f"{self.settings.year_start}-{self.settings.year_end}",
                    ),
                )
                artifacts.update({f"dsr_{k}": v for k, v in paths.items()})
                per["WS_DSR"] = {
                    "status": "ok",
                    "observations": len(obs),
                    "url": url,
                    "role": "debt_service",
                }
            except Exception as exc:  # noqa: BLE001
                per["WS_DSR"] = {"status": "error", "error": str(exc)}

            if include_aux:
                for flow in AUX_DATAFLOWS:
                    try:
                        text, url = self.fetch_dataflow_csv(flow)
                        # WS_TC is large (~30MB / 180k rows) — still ingest with filter.
                        obs = self.rows_from_aux(flow, text, url=url)
                        paths = self.writer.write(
                            self.source_id,
                            flow,
                            obs,
                            provenance=Provenance(
                                source=self.source_id,
                                indicator_code=flow,
                                definition=f"BIS {flow} auxiliary (NOT DSR)",
                                url=url,
                                year=f"{self.settings.year_start}-{self.settings.year_end}",
                            ),
                        )
                        artifacts[f"{flow}_parquet"] = paths.get("parquet")  # type: ignore[assignment]
                        per[flow] = {
                            "status": "ok",
                            "observations": len(obs),
                            "url": url,
                            "role": "auxiliary_not_dsr",
                        }
                    except Exception as exc:  # noqa: BLE001
                        per[flow] = {"status": "error", "error": str(exc)}

            failed = [k for k, v in per.items() if v.get("status") == "error"]
            # DSR failure is fatal for this collector job; aux failures are logged.
            ok = per.get("WS_DSR", {}).get("status") == "ok"
            return CollectorResult(
                source_id=self.source_id,
                ok=ok,
                message=(
                    f"BIS collect finished (DSR ok={ok}; "
                    f"failed={failed or 'none'})"
                ),
                artifacts={k: v for k, v in artifacts.items() if v is not None},
                stats={"per_flow": per, "failed": failed},
            )
        return super().collect(**kwargs)
