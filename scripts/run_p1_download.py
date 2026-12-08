#!/usr/bin/env python3
"""Run HEFI Phase 2 P1 downloads (WID → BIS → PIP → Eurostat → UN SDG).

Priority order matches docs/hefi-phase2-indicator-scheme.md §5.2.
Does NOT compute composite HEFI. Large raw/parquet/cache stay gitignored.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hefi.collectors.bis import BISCollector
from hefi.collectors.eurostat import EurostatCollector
from hefi.collectors.un_sdg import UNSDGCollector
from hefi.collectors.wid import WIDCollector
from hefi.collectors.world_bank_pip import WorldBankPIPCollector
from hefi.config import load_settings
from hefi.deliverables import ensure_deliverable_skeletons
from hefi.deliverables.update import (
    append_download_log,
    append_quality_issues,
    replace_coverage,
    upsert_indicator_dictionary,
    write_manifest_json,
)
from hefi.utils.output import utc_now_iso

logger = logging.getLogger("hefi.p1")

SOURCE_ORDER = ("wid", "bis_stats", "wb_pip", "eurostat", "un_sdg")


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def coverage_from_parquet(parquet_dir: Path, source_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    source_dir = parquet_dir / source_id
    if not source_dir.exists():
        return rows
    for path in sorted(source_dir.glob("*.parquet")):
        try:
            frame = pd.read_parquet(path, columns=["indicator_code", "geo_code", "year"])
        except Exception:  # noqa: BLE001
            try:
                frame = pd.read_parquet(path)
            except Exception as exc:  # noqa: BLE001
                logger.warning("coverage read failed %s: %s", path, exc)
                continue
        if frame.empty:
            continue
        code = (
            str(frame["indicator_code"].dropna().iloc[0])
            if "indicator_code" in frame.columns and frame["indicator_code"].notna().any()
            else path.stem
        )
        # For multi-indicator files, emit one coverage row per indicator_code.
        if "indicator_code" in frame.columns:
            for ind, grp in frame.groupby("indicator_code", dropna=False):
                years = pd.to_numeric(grp.get("year"), errors="coerce").dropna()
                geos = grp.get("geo_code")
                n_geo = int(geos.nunique()) if geos is not None else 0
                sample = (
                    ",".join(sorted(geos.dropna().astype(str).unique())[:12])
                    if geos is not None
                    else ""
                )
                rows.append(
                    {
                        "source_id": source_id,
                        "indicator_code": str(ind),
                        "geo_code": f"n={n_geo}",
                        "year_min": int(years.min()) if len(years) else "",
                        "year_max": int(years.max()) if len(years) else "",
                        "n_years": int(years.nunique()) if len(years) else 0,
                        "n_obs": int(len(grp)),
                        "missingness_notes": (
                            f"parquet={path.name}; sample_geos={sample}"
                        ),
                    }
                )
        else:
            years = pd.to_numeric(frame.get("year"), errors="coerce").dropna()
            geos = frame.get("geo_code")
            n_geo = int(geos.nunique()) if geos is not None else 0
            rows.append(
                {
                    "source_id": source_id,
                    "indicator_code": code,
                    "geo_code": f"n={n_geo}",
                    "year_min": int(years.min()) if len(years) else "",
                    "year_max": int(years.max()) if len(years) else "",
                    "n_years": int(years.nunique()) if len(years) else 0,
                    "n_obs": int(len(frame)),
                    "missingness_notes": f"parquet={path.name}",
                }
            )
    return rows


def merge_coverage(settings, p1_sources: list[str]) -> list[dict[str, Any]]:
    path = settings.deliverables_dir / "data_coverage.csv"
    existing: list[dict[str, Any]] = []
    if path.exists() and path.stat().st_size > 0:
        existing = pd.read_csv(path).fillna("").to_dict(orient="records")
    kept = [r for r in existing if r.get("source_id") not in set(p1_sources)]
    new_rows: list[dict[str, Any]] = []
    for sid in p1_sources:
        new_rows.extend(coverage_from_parquet(settings.parquet_dir, sid))
    merged = kept + new_rows
    replace_coverage(settings.deliverables_dir, merged)
    return merged


def log_result(
    settings,
    *,
    run_id: str,
    source_id: str,
    started: str,
    result,
    url: str = "",
    notes: str = "",
) -> None:
    finished = utc_now_iso()
    status = "ok" if result.ok else "error"
    n_records = ""
    stats = result.stats or {}
    for key in (
        "observations",
        "survey_observations",
        "total_observations",
    ):
        if key in stats:
            n_records = stats[key]
            break
    append_download_log(
        settings.deliverables_dir,
        [
            {
                "run_id": f"{run_id}-{source_id}",
                "source_id": source_id,
                "started_at": started,
                "finished_at": finished,
                "status": status,
                "bytes_downloaded": stats.get("zip_bytes", ""),
                "n_records": n_records,
                "url": url or stats.get("url", ""),
                "cache_hit": stats.get("cache_hit", ""),
                "error": "" if result.ok else result.message,
                "notes": notes or result.message,
            }
        ],
    )
    if not result.ok:
        append_quality_issues(
            settings.deliverables_dir,
            [
                {
                    "issue_id": f"{run_id}-{source_id}",
                    "source_id": source_id,
                    "indicator_code": "",
                    "geo_code": "",
                    "year": "",
                    "severity": "high",
                    "description": result.message,
                    "resolution_status": "open",
                    "notes": "P1 ingest",
                }
            ],
        )


def dictionary_rows_p1() -> list[dict[str, Any]]:
    return [
        {
            "indicator_id": "wid:adiinc992j",
            "source_id": "wid",
            "indicator_code": "adiinc992j",
            "name": "Average post-tax disposable income (adults, equal-split)",
            "unit": "local/PPP per WID metadata",
            "definition": "WID adiinc992j — Full HEFI D2 Y_d candidate",
            "hefi_theme": "economic_surplus_shared_growth",
            "frequency": "A",
            "geo_level": "country_wid_alpha2_mapped_iso3",
            "nominal_or_real": "see_wid_metadata",
            "mean_or_median": "mean",
            "household_or_individual": "equal_split_adults",
            "pre_or_post_tax": "post_tax",
            "observed_or_estimated": "wid_constructed",
            "notes": "Stored as variable:percentile rows",
        },
        {
            "indicator_id": "wid:shweal992j",
            "source_id": "wid",
            "indicator_code": "shweal992j",
            "name": "Net personal wealth share (adults, equal-split)",
            "unit": "share",
            "definition": "WID shweal992j — Full HEFI D3 asset satellite / D5",
            "hefi_theme": "economic_resilience_shared_growth",
            "frequency": "A",
            "geo_level": "country_wid_alpha2_mapped_iso3",
            "nominal_or_real": "n/a_share",
            "mean_or_median": "share",
            "household_or_individual": "equal_split_adults",
            "pre_or_post_tax": "n/a",
            "observed_or_estimated": "wid_constructed",
            "notes": "",
        },
        {
            "indicator_id": "bis_stats:WS_DSR:H",
            "source_id": "bis_stats",
            "indicator_code": "WS_DSR:H",
            "name": "Household debt service ratio",
            "unit": "percent",
            "definition": "Interest + amortisation as % of income; NOT credit stock",
            "hefi_theme": "economic_resilience",
            "frequency": "Q",
            "geo_level": "bis_reporting_economies",
            "nominal_or_real": "n/a",
            "mean_or_median": "n/a",
            "household_or_individual": "household_sector",
            "pre_or_post_tax": "n/a",
            "observed_or_estimated": "bis_official",
            "notes": "WS_TC / WS_CREDIT_GAP are auxiliary only",
        },
        {
            "indicator_id": "bis_stats:WS_CREDIT_GAP",
            "source_id": "bis_stats",
            "indicator_code": "WS_CREDIT_GAP",
            "name": "Credit-to-GDP gap (auxiliary)",
            "unit": "percentage_points",
            "definition": "Auxiliary credit overheating — FORBIDDEN as DSR",
            "hefi_theme": "economic_resilience",
            "frequency": "Q",
            "geo_level": "bis_reporting_economies",
            "nominal_or_real": "n/a",
            "mean_or_median": "n/a",
            "household_or_individual": "sector_tagged",
            "pre_or_post_tax": "n/a",
            "observed_or_estimated": "bis_official",
            "notes": "role=auxiliary_not_dsr",
        },
        {
            "indicator_id": "bis_stats:WS_TC",
            "source_id": "bis_stats",
            "indicator_code": "WS_TC",
            "name": "Total credit (stock; auxiliary)",
            "unit": "varies",
            "definition": "Credit STOCK — must never substitute for debt service",
            "hefi_theme": "economic_resilience",
            "frequency": "Q",
            "geo_level": "bis_reporting_economies",
            "nominal_or_real": "mixed",
            "mean_or_median": "n/a",
            "household_or_individual": "sector_tagged",
            "pre_or_post_tax": "n/a",
            "observed_or_estimated": "bis_official",
            "notes": "FORBIDDEN_as_debt_service",
        },
        {
            "indicator_id": "wb_pip:gini",
            "source_id": "wb_pip",
            "indicator_code": "pip:gini",
            "name": "Gini (PIP)",
            "unit": "index_0_1",
            "definition": "PIP survey gini; mark interpolated separately",
            "hefi_theme": "shared_growth",
            "frequency": "A",
            "geo_level": "country_iso3",
            "nominal_or_real": "n/a",
            "mean_or_median": "n/a",
            "household_or_individual": "survey_welfare",
            "pre_or_post_tax": "welfare_type_tagged",
            "observed_or_estimated": "survey_when_is_interpolated_false",
            "notes": "Prefer obs_status=survey",
        },
        {
            "indicator_id": "wb_pip:mean",
            "source_id": "wb_pip",
            "indicator_code": "pip:mean",
            "name": "Survey mean welfare (PIP)",
            "unit": "PPP_per_day_approx",
            "definition": "PIP mean — candidate check for D2 Y_d (not WID)",
            "hefi_theme": "economic_surplus_shared_growth",
            "frequency": "A",
            "geo_level": "country_iso3",
            "nominal_or_real": "real_ppp",
            "mean_or_median": "mean",
            "household_or_individual": "survey_welfare",
            "pre_or_post_tax": "welfare_type_tagged",
            "observed_or_estimated": "survey_when_is_interpolated_false",
            "notes": "",
        },
        {
            "indicator_id": "eurostat:ilc_di03",
            "source_id": "eurostat",
            "indicator_code": "ilc_di03",
            "name": "Mean and median income by age and sex",
            "unit": "EUR_PPS_varies",
            "definition": "EU-SILC income — regional enrichment for D2",
            "hefi_theme": "economic_surplus",
            "frequency": "A",
            "geo_level": "EU_EFTA",
            "nominal_or_real": "see_unit_dim",
            "mean_or_median": "both_via_statinfo",
            "household_or_individual": "person",
            "pre_or_post_tax": "disposable_typical",
            "observed_or_estimated": "survey",
            "notes": "Filtered sex=T age=TOTAL when collecting hefi mode",
        },
        {
            "indicator_id": "un_sdg:SL_DOM_TSPDCW",
            "source_id": "un_sdg",
            "indicator_code": "SL_DOM_TSPDCW",
            "name": "Proportion of time on unpaid care work",
            "unit": "percent",
            "definition": "SDG 5.4.1 — sparse; do not impute",
            "hefi_theme": "time_freedom",
            "frequency": "A",
            "geo_level": "m49",
            "nominal_or_real": "n/a",
            "mean_or_median": "n/a",
            "household_or_individual": "person",
            "pre_or_post_tax": "n/a",
            "observed_or_estimated": "sdg_reported",
            "notes": "geo_code is M49 until ISO3 crosswalk applied",
        },
    ]


def run_wid(settings, run_id: str, *, countries: list[str] | None) -> dict[str, Any]:
    collector = WIDCollector(settings)
    started = utc_now_iso()
    try:
        if countries:
            result = collector.collect(mode="countries", countries=countries)
        else:
            result = collector.collect(mode="bulk_filtered")
        log_result(
            settings,
            run_id=run_id,
            source_id="wid",
            started=started,
            result=result,
            url=collector.all_data_url,
            notes="wealth+after-tax/pre-tax income 992j filtered",
        )
        return {"ok": result.ok, "message": result.message, "stats": result.stats}
    finally:
        collector.close()


def run_bis(settings, run_id: str, *, include_aux: bool) -> dict[str, Any]:
    collector = BISCollector(settings)
    started = utc_now_iso()
    try:
        result = collector.collect(mode="hefi", include_aux=include_aux)
        # Log per-flow detail
        per = (result.stats or {}).get("per_flow") or {}
        finished = utc_now_iso()
        rows = []
        for flow, info in per.items():
            rows.append(
                {
                    "run_id": f"{run_id}-bis_stats-{flow}",
                    "source_id": "bis_stats",
                    "started_at": started,
                    "finished_at": finished,
                    "status": info.get("status"),
                    "bytes_downloaded": "",
                    "n_records": info.get("observations", ""),
                    "url": info.get("url", ""),
                    "cache_hit": "",
                    "error": info.get("error", ""),
                    "notes": info.get("role", ""),
                }
            )
            if info.get("status") == "error":
                append_quality_issues(
                    settings.deliverables_dir,
                    [
                        {
                            "issue_id": f"{run_id}-bis-{flow}",
                            "source_id": "bis_stats",
                            "indicator_code": flow,
                            "geo_code": "",
                            "year": "",
                            "severity": "high" if flow == "WS_DSR" else "medium",
                            "description": info.get("error", "failed"),
                            "resolution_status": "open",
                            "notes": "P1 BIS",
                        }
                    ],
                )
        if rows:
            append_download_log(settings.deliverables_dir, rows)
        return {"ok": result.ok, "message": result.message, "stats": result.stats}
    finally:
        collector.close()


def run_pip(settings, run_id: str) -> dict[str, Any]:
    collector = WorldBankPIPCollector(settings)
    started = utc_now_iso()
    try:
        result = collector.collect(mode="survey", fill_gaps=False)
        log_result(
            settings,
            run_id=run_id,
            source_id="wb_pip",
            started=started,
            result=result,
            url=(result.stats or {}).get("url", ""),
            notes="survey rows only; interpolated excluded from primary parquet",
        )
        return {"ok": result.ok, "message": result.message, "stats": result.stats}
    finally:
        collector.close()


def run_eurostat(settings, run_id: str) -> dict[str, Any]:
    collector = EurostatCollector(settings)
    started = utc_now_iso()
    try:
        p1 = (settings.raw.get("p1") or {}) if hasattr(settings, "raw") else {}
        datasets = list(p1.get("eurostat_datasets") or ["ilc_di03", "prc_hicp_aind"])
        result = collector.collect(mode="hefi", datasets=datasets)
        finished = utc_now_iso()
        per = (result.stats or {}).get("per_dataset") or {}
        rows = []
        for ds, info in per.items():
            rows.append(
                {
                    "run_id": f"{run_id}-eurostat-{ds}",
                    "source_id": "eurostat",
                    "started_at": started,
                    "finished_at": finished,
                    "status": info.get("status"),
                    "bytes_downloaded": "",
                    "n_records": info.get("observations", ""),
                    "url": info.get("url", ""),
                    "cache_hit": "",
                    "error": info.get("error", ""),
                    "notes": f"raw_values={info.get('raw_values', '')}",
                }
            )
            if info.get("status") == "error":
                append_quality_issues(
                    settings.deliverables_dir,
                    [
                        {
                            "issue_id": f"{run_id}-eurostat-{ds}",
                            "source_id": "eurostat",
                            "indicator_code": ds,
                            "geo_code": "",
                            "year": "",
                            "severity": "medium",
                            "description": info.get("error", "failed"),
                            "resolution_status": "open",
                            "notes": "P1 Eurostat enrichment",
                        }
                    ],
                )
        if rows:
            append_download_log(settings.deliverables_dir, rows)
        return {"ok": result.ok, "message": result.message, "stats": result.stats}
    finally:
        collector.close()


def run_un_sdg(settings, run_id: str) -> dict[str, Any]:
    collector = UNSDGCollector(settings)
    started = utc_now_iso()
    try:
        p1 = settings.raw.get("p1") or {}
        series = list(
            p1.get("un_sdg_series")
            or ["SL_DOM_TSPDCW", "SL_DOM_TSPDDC", "SL_DOM_TSPD"]
        )
        result = collector.collect(mode="hefi", series=series)
        finished = utc_now_iso()
        per = (result.stats or {}).get("per_series") or {}
        rows = []
        for code, info in per.items():
            rows.append(
                {
                    "run_id": f"{run_id}-un_sdg-{code}",
                    "source_id": "un_sdg",
                    "started_at": started,
                    "finished_at": finished,
                    "status": info.get("status"),
                    "bytes_downloaded": "",
                    "n_records": info.get("observations", ""),
                    "url": info.get("url", ""),
                    "cache_hit": "",
                    "error": info.get("error", ""),
                    "notes": f"api_rows={info.get('api_rows', '')};geos={info.get('geos', '')}",
                }
            )
            if info.get("status") == "error":
                append_quality_issues(
                    settings.deliverables_dir,
                    [
                        {
                            "issue_id": f"{run_id}-un_sdg-{code}",
                            "source_id": "un_sdg",
                            "indicator_code": code,
                            "geo_code": "",
                            "year": "",
                            "severity": "medium",
                            "description": info.get("error", "failed"),
                            "resolution_status": "open",
                            "notes": "P1 unpaid care sparse series",
                        }
                    ],
                )
        if rows:
            append_download_log(settings.deliverables_dir, rows)
        return {"ok": result.ok, "message": result.message, "stats": result.stats}
    finally:
        collector.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        choices=[*SOURCE_ORDER, "all"],
        default="all",
    )
    parser.add_argument(
        "--wid-countries",
        nargs="*",
        default=None,
        help="Optional WID alpha-2 list (default: full bulk zip filtered)",
    )
    parser.add_argument(
        "--skip-bis-aux",
        action="store_true",
        help="Skip WS_CREDIT_GAP / WS_TC (still download WS_DSR)",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    settings = load_settings()
    ensure_deliverable_skeletons(settings.deliverables_dir)
    (settings.data_dir / "manifests").mkdir(parents=True, exist_ok=True)

    # Longer HTTP timeout for P1 bulk (WID zip ~820MB; BIS WS_TC ~30MB).
    settings.timeout_seconds = max(settings.timeout_seconds, 600.0)

    run_id = f"p1-{_now_stamp()}"
    summary: dict[str, Any] = {
        "run_id": run_id,
        "phase": "P1",
        "year_window": f"{settings.year_start}-{settings.year_end}",
        "started_at": utc_now_iso(),
        "priority_order": list(SOURCE_ORDER),
        "sources": {},
        "note": "No composite HEFI computed. Full gaps tracked in stats.",
    }

    upsert_indicator_dictionary(settings.deliverables_dir, dictionary_rows_p1())

    ran: list[str] = []
    if args.only in ("all", "wid"):
        logger.info("P1-1 WID wealth + after-tax/pre-tax income")
        summary["sources"]["wid"] = run_wid(
            settings, run_id, countries=args.wid_countries
        )
        ran.append("wid")
    if args.only in ("all", "bis_stats"):
        logger.info("P1-2 BIS WS_DSR (+ aux unless skipped)")
        summary["sources"]["bis_stats"] = run_bis(
            settings, run_id, include_aux=not args.skip_bis_aux
        )
        ran.append("bis_stats")
    if args.only in ("all", "wb_pip"):
        logger.info("P1-3 World Bank PIP survey rows")
        summary["sources"]["wb_pip"] = run_pip(settings, run_id)
        ran.append("wb_pip")
    if args.only in ("all", "eurostat"):
        logger.info("P1-4 Eurostat enrichment")
        summary["sources"]["eurostat"] = run_eurostat(settings, run_id)
        ran.append("eurostat")
    if args.only in ("all", "un_sdg"):
        logger.info("P1-5 UN SDG unpaid care")
        summary["sources"]["un_sdg"] = run_un_sdg(settings, run_id)
        ran.append("un_sdg")

    coverage = merge_coverage(settings, ran)
    summary["coverage_rows_total"] = len(coverage)
    summary["coverage_rows_p1"] = len(
        [r for r in coverage if r.get("source_id") in set(ran)]
    )
    summary["finished_at"] = utc_now_iso()
    summary["data_layout"] = {
        "raw": str(settings.raw_dir),
        "cache": str(settings.cache_dir),
        "parquet": str(settings.parquet_dir),
        "staged_csv": str(settings.staged_dir),
        "duckdb": str(settings.duckdb_path),
        "deliverables": str(settings.deliverables_dir),
        "note": "Large raw/cache/parquet/duckdb paths are gitignored; commit metadata only.",
    }

    manifest_path = settings.data_dir / "manifests" / f"{run_id}.json"
    write_manifest_json(manifest_path, summary)
    latest = settings.data_dir / "manifests" / "p1_latest.json"
    write_manifest_json(latest, summary)

    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    ok = all(v.get("ok", False) for v in summary["sources"].values()) if summary["sources"] else False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
