#!/usr/bin/env python3
"""Run HEFI Phase 1 P0 downloads (WDI + ILOSTAT + OECD) and refresh deliverables.

Large raw/parquet/cache files stay under data/ (gitignored). This script writes
commit-friendly metadata under data/deliverables/ and data/manifests/.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hefi.collectors import get_collector
from hefi.collectors.ilostat import ILOSTATCollector
from hefi.collectors.oecd import OECDCollector
from hefi.collectors.world_bank_wdi import WorldBankWDICollector
from hefi.config import load_settings
from hefi.deliverables import ensure_deliverable_skeletons
from hefi.deliverables.update import (
    append_download_log,
    append_quality_issues,
    replace_coverage,
    replace_geography,
    upsert_indicator_dictionary,
    write_manifest_json,
)
from hefi.utils.output import utc_now_iso

DEFAULT_CANDIDATES = Path(
    "/cursor/stores/self/internal/source-survey/indicator_candidates.csv"
)
DEFAULT_OECD_QUERIES = ROOT / "config" / "p0_oecd_queries.yaml"

logger = logging.getLogger("hefi.p0")


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def load_candidates(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def candidates_for(source_id: str, rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return [r for r in rows if r.get("source_id") == source_id]


def coverage_from_parquet(parquet_dir: Path, source_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    source_dir = parquet_dir / source_id
    if not source_dir.exists():
        return rows
    for path in sorted(source_dir.glob("*.parquet")):
        try:
            frame = pd.read_parquet(path, columns=["indicator_code", "geo_code", "year"])
        except Exception:  # noqa: BLE001
            frame = pd.read_parquet(path)
        if frame.empty:
            continue
        code = str(frame["indicator_code"].dropna().iloc[0]) if "indicator_code" in frame else path.stem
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


def build_wdi_dictionary(
    candidates: list[dict[str, str]], meta_by_code: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    out = []
    for row in candidates:
        code = row["indicator_or_series_code"]
        meta = meta_by_code.get(code, {})
        out.append(
            {
                "indicator_id": f"wb_wdi:{code}",
                "source_id": "wb_wdi",
                "indicator_code": code,
                "name": meta.get("name") or row.get("indicator_name_or_label") or "",
                "unit": meta.get("unit") or "",
                "definition": (meta.get("sourceNote") or row.get("evidence") or "")[:2000],
                "hefi_theme": row.get("hefi_theme") or "",
                "frequency": "A",
                "geo_level": "country_or_aggregate",
                "nominal_or_real": "",
                "mean_or_median": "",
                "household_or_individual": "",
                "pre_or_post_tax": "",
                "observed_or_estimated": "mixed_see_sourceNote",
                "notes": row.get("candidate_variable") or "",
            }
        )
    return out


def build_ilo_dictionary(
    candidates: list[dict[str, str]], toc: pd.DataFrame | None
) -> list[dict[str, Any]]:
    toc_map: dict[str, dict[str, Any]] = {}
    if toc is not None and not toc.empty:
        id_col = "id" if "id" in toc.columns else None
        if id_col:
            for _, r in toc.iterrows():
                toc_map[str(r[id_col])] = r.to_dict()
    out = []
    for row in candidates:
        code = row["indicator_or_series_code"]
        t = toc_map.get(code, {})
        out.append(
            {
                "indicator_id": f"ilostat:{code}",
                "source_id": "ilostat",
                "indicator_code": code,
                "name": t.get("indicator.label")
                or row.get("indicator_name_or_label")
                or "",
                "unit": t.get("unit_measure.label") or t.get("unit_measure") or "",
                "definition": str(t.get("description.label") or "")[:2000],
                "hefi_theme": row.get("hefi_theme") or "",
                "frequency": t.get("freq") or "A",
                "geo_level": "ref_area",
                "nominal_or_real": "",
                "mean_or_median": "",
                "household_or_individual": "individual_or_employed_person",
                "pre_or_post_tax": "",
                "observed_or_estimated": "check_database_field",
                "notes": row.get("candidate_variable") or "",
            }
        )
    return out


def build_oecd_dictionary(queries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for q in queries:
        code = q["dataflow"]
        out.append(
            {
                "indicator_id": f"oecd_de:{code}:{q.get('label')}",
                "source_id": "oecd_de",
                "indicator_code": code,
                "name": q.get("label") or code,
                "unit": "",
                "definition": f"OECD SDMX dataflow {q.get('agency')},{code} key={q.get('key')}",
                "hefi_theme": q.get("hefi_theme") or "",
                "frequency": "A",
                "geo_level": "OECD_members_partners",
                "nominal_or_real": "",
                "mean_or_median": "",
                "household_or_individual": "",
                "pre_or_post_tax": "",
                "observed_or_estimated": "official_oecd",
                "notes": "Rate-limited source; cached locally",
            }
        )
    return out


def geography_from_wb(countries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for c in countries:
        region = (c.get("region") or {}).get("value") or ""
        income = (c.get("incomeLevel") or {}).get("value") or ""
        # Skip aggregates placeholders sometimes marked differently; keep all codes.
        rows.append(
            {
                "geo_code": c.get("id") or "",
                "geo_name": c.get("name") or "",
                "iso2": c.get("iso2Code") or "",
                "iso3": c.get("id") or "",
                "region": region,
                "income_group": income,
                "source_id": "wb_wdi",
                "source_geo_code": c.get("id") or "",
                "notes": c.get("capitalCity") or "",
            }
        )
    return rows


def run_wdi(settings, candidates: list[dict[str, str]], run_id: str) -> dict[str, Any]:
    codes = [r["indicator_or_series_code"] for r in candidates]
    collector = WorldBankWDICollector(settings)
    started = utc_now_iso()
    try:
        # Enrich dictionary with official metadata where cheap.
        meta_by_code: dict[str, dict[str, Any]] = {}
        try:
            catalog = collector.list_indicators()
            wanted = set(codes)
            for item in catalog:
                if item.get("id") in wanted:
                    meta_by_code[item["id"]] = item
        except Exception as exc:  # noqa: BLE001
            logger.warning("WDI catalog enrichment failed: %s", exc)

        result = collector.collect(mode="api", indicators=codes)
        countries = []
        try:
            countries = collector.fetch_countries()
            replace_geography(
                settings.deliverables_dir, geography_from_wb(countries)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("WDI geography fetch failed: %s", exc)
            append_quality_issues(
                settings.deliverables_dir,
                [
                    {
                        "issue_id": f"{run_id}-wb-geo",
                        "source_id": "wb_wdi",
                        "indicator_code": "",
                        "geo_code": "",
                        "year": "",
                        "severity": "medium",
                        "description": f"geography fetch failed: {exc}",
                        "resolution_status": "open",
                        "notes": "",
                    }
                ],
            )

        upsert_indicator_dictionary(
            settings.deliverables_dir, build_wdi_dictionary(candidates, meta_by_code)
        )
        finished = utc_now_iso()
        per = (result.stats or {}).get("per_code") or {}
        log_rows = []
        for code, info in per.items():
            log_rows.append(
                {
                    "run_id": f"{run_id}-wb_wdi-{code}",
                    "source_id": "wb_wdi",
                    "started_at": started,
                    "finished_at": finished,
                    "status": info.get("status"),
                    "bytes_downloaded": "",
                    "n_records": info.get("observations", ""),
                    "url": f"https://api.worldbank.org/v2/country/all/indicator/{code}",
                    "cache_hit": "",
                    "error": info.get("error", ""),
                    "notes": f"api_rows={info.get('api_rows', '')}",
                }
            )
        if log_rows:
            append_download_log(settings.deliverables_dir, log_rows)
        for code, info in per.items():
            if info.get("status") == "error":
                append_quality_issues(
                    settings.deliverables_dir,
                    [
                        {
                            "issue_id": f"{run_id}-wb-{code}",
                            "source_id": "wb_wdi",
                            "indicator_code": code,
                            "geo_code": "",
                            "year": "",
                            "severity": "high",
                            "description": info.get("error", "download failed"),
                            "resolution_status": "open",
                            "notes": "P0 WDI selective API",
                        }
                    ],
                )
        return {
            "ok": result.ok,
            "message": result.message,
            "stats": result.stats,
            "n_countries": len(countries),
        }
    finally:
        collector.close()


def run_ilo(settings, candidates: list[dict[str, str]], run_id: str) -> dict[str, Any]:
    ids = [r["indicator_or_series_code"] for r in candidates]
    # Include verified extras from survey priority list if missing.
    for extra in ["EMP_2EMP_SEX_ECO_NB_A", "SDG_0852_SEX_AGE_RT_A"]:
        if extra not in ids:
            ids.append(extra)
    collector = ILOSTATCollector(settings)
    started = utc_now_iso()
    try:
        toc = None
        try:
            toc = collector.fetch_toc()
        except Exception as exc:  # noqa: BLE001
            logger.warning("ILO TOC prefetch failed: %s", exc)
        result = collector.collect(mode="bulk_selected", indicator_ids=ids)
        # Rebuild candidate list rows for dictionary for extras
        cand_map = {r["indicator_or_series_code"]: r for r in candidates}
        for extra in ids:
            cand_map.setdefault(
                extra,
                {
                    "indicator_or_series_code": extra,
                    "indicator_name_or_label": extra,
                    "hefi_theme": "",
                    "candidate_variable": "survey_extra",
                },
            )
        upsert_indicator_dictionary(
            settings.deliverables_dir,
            build_ilo_dictionary(list(cand_map.values()), toc),
        )
        finished = utc_now_iso()
        per = (result.stats or {}).get("per_id") or {}
        log_rows = []
        for iid, info in per.items():
            log_rows.append(
                {
                    "run_id": f"{run_id}-ilostat-{iid}",
                    "source_id": "ilostat",
                    "started_at": started,
                    "finished_at": finished,
                    "status": info.get("status"),
                    "bytes_downloaded": info.get("raw_bytes", ""),
                    "n_records": info.get("observations", ""),
                    "url": f"https://rplumber.ilo.org/data/indicator?id={iid}&format=csv.gz",
                    "cache_hit": "",
                    "error": info.get("error", ""),
                    "notes": "rplumber bulk csv.gz; SDMX data avoided",
                }
            )
        if log_rows:
            append_download_log(settings.deliverables_dir, log_rows)
        for iid, info in per.items():
            if info.get("status") == "error":
                append_quality_issues(
                    settings.deliverables_dir,
                    [
                        {
                            "issue_id": f"{run_id}-ilo-{iid}",
                            "source_id": "ilostat",
                            "indicator_code": iid,
                            "geo_code": "",
                            "year": "",
                            "severity": "high",
                            "description": info.get("error", "download failed"),
                            "resolution_status": "open",
                            "notes": "P0 ILOSTAT bulk",
                        }
                    ],
                )
        return {"ok": result.ok, "message": result.message, "stats": result.stats}
    finally:
        collector.close()


def run_oecd(settings, query_path: Path, run_id: str) -> dict[str, Any]:
    cfg = yaml.safe_load(query_path.read_text(encoding="utf-8")) or {}
    year_start = str(cfg.get("year_start") or settings.year_start)
    year_end = str(settings.year_end)
    queries = []
    for q in cfg.get("queries") or []:
        item = dict(q)
        item["start_period"] = year_start
        item["end_period"] = year_end
        queries.append(item)

    collector = OECDCollector(settings)
    started = utc_now_iso()
    try:
        # Structure listing once (cached) — does not spend data quota the same way.
        try:
            collector.list_dataflows()
        except Exception as exc:  # noqa: BLE001
            logger.warning("OECD dataflow list failed: %s", exc)
            append_quality_issues(
                settings.deliverables_dir,
                [
                    {
                        "issue_id": f"{run_id}-oecd-dataflows",
                        "source_id": "oecd_de",
                        "indicator_code": "",
                        "geo_code": "",
                        "year": "",
                        "severity": "medium",
                        "description": f"dataflow list failed: {exc}",
                        "resolution_status": "open",
                        "notes": "",
                    }
                ],
            )

        result = collector.collect(mode="selected", queries=queries)
        upsert_indicator_dictionary(settings.deliverables_dir, build_oecd_dictionary(queries))
        finished = utc_now_iso()
        log_rows = []
        for item in (result.stats or {}).get("results") or []:
            qid = item.get("id", "")
            log_rows.append(
                {
                    "run_id": f"{run_id}-oecd-{abs(hash(qid)) % 10_000_000}",
                    "source_id": "oecd_de",
                    "started_at": started,
                    "finished_at": finished,
                    "status": item.get("status"),
                    "bytes_downloaded": "",
                    "n_records": item.get("observations", ""),
                    "url": item.get("url", ""),
                    "cache_hit": "",
                    "error": item.get("error", ""),
                    "notes": qid[:500],
                }
            )
            if item.get("status") == "error":
                append_quality_issues(
                    settings.deliverables_dir,
                    [
                        {
                            "issue_id": f"{run_id}-oecd-{abs(hash(qid)) % 10_000_000}",
                            "source_id": "oecd_de",
                            "indicator_code": qid.split("|")[1] if "|" in qid else "",
                            "geo_code": "",
                            "year": "",
                            "severity": "high",
                            "description": item.get("error", "download failed"),
                            "resolution_status": "open",
                            "notes": "May be bad dimension key or rate limit; retry with cache",
                        }
                    ],
                )
        if log_rows:
            append_download_log(settings.deliverables_dir, log_rows)
        return {"ok": result.ok, "message": result.message, "stats": result.stats}
    finally:
        collector.close()


def refresh_coverage(settings) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for source_id in ("wb_wdi", "ilostat", "oecd_de"):
        rows.extend(coverage_from_parquet(settings.parquet_dir, source_id))
    replace_coverage(settings.deliverables_dir, rows)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--oecd-queries", type=Path, default=DEFAULT_OECD_QUERIES)
    parser.add_argument(
        "--only",
        choices=["wb_wdi", "ilostat", "oecd_de", "all"],
        default="all",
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

    candidates = load_candidates(args.candidates)
    run_id = f"p0-{_now_stamp()}"
    summary: dict[str, Any] = {
        "run_id": run_id,
        "year_window": f"{settings.year_start}-{settings.year_end}",
        "started_at": utc_now_iso(),
        "sources": {},
    }

    if args.only in ("all", "wb_wdi"):
        logger.info("Starting WDI selective download")
        summary["sources"]["wb_wdi"] = run_wdi(
            settings, candidates_for("wb_wdi", candidates), run_id
        )
    if args.only in ("all", "ilostat"):
        logger.info("Starting ILOSTAT bulk download")
        summary["sources"]["ilostat"] = run_ilo(
            settings, candidates_for("ilostat", candidates), run_id
        )
    if args.only in ("all", "oecd_de"):
        logger.info("Starting OECD prioritized download")
        summary["sources"]["oecd_de"] = run_oecd(settings, args.oecd_queries, run_id)

    coverage = refresh_coverage(settings)
    summary["coverage_rows"] = len(coverage)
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
    latest = settings.data_dir / "manifests" / "p0_latest.json"
    write_manifest_json(latest, summary)

    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    ok = all(v.get("ok", True) for v in summary["sources"].values()) if summary["sources"] else False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
