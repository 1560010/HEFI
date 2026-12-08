"""Orchestrate Basic HEFI dimensional compute + outputs + validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from hefi.compute.dimensions import (
    build_country_year_wide,
    compute_d1,
    compute_d2,
    compute_d3,
    compute_d4,
    compute_d5,
)
from hefi.compute.formulas import FORMULA_IDS, H_REF_PAID_HOURS
from hefi.compute.loaders import (
    load_geography,
    non_aggregate_iso3,
    priority_ready_countries,
)
from hefi.compute.validate import run_validation_gates
from hefi.config import Settings
from hefi.deliverables.update import append_download_log, write_manifest_json
from hefi.utils.output import utc_now_iso


def _write_outputs(
    settings: Settings,
    *,
    metrics: pd.DataFrame,
    wide: pd.DataFrame,
    coverage: pd.DataFrame,
    validation: dict[str, Any],
) -> dict[str, Path]:
    out_parquet = settings.parquet_dir / "hefi_basic"
    out_csv = settings.staged_dir / "hefi_basic"
    out_parquet.mkdir(parents=True, exist_ok=True)
    out_csv.mkdir(parents=True, exist_ok=True)
    settings.duckdb_path.parent.mkdir(parents=True, exist_ok=True)

    paths: dict[str, Path] = {}
    metrics_pq = out_parquet / "dimensional_metrics_long.parquet"
    wide_pq = out_parquet / "country_year_metrics.parquet"
    cov_pq = out_parquet / "coverage_by_dimension.parquet"
    metrics.to_parquet(metrics_pq, index=False)
    wide.to_parquet(wide_pq, index=False)
    coverage.to_parquet(cov_pq, index=False)
    paths["metrics_parquet"] = metrics_pq
    paths["wide_parquet"] = wide_pq
    paths["coverage_parquet"] = cov_pq

    metrics_csv = out_csv / "dimensional_metrics_long.csv"
    wide_csv = out_csv / "country_year_metrics.csv"
    cov_csv = out_csv / "coverage_by_dimension.csv"
    metrics.to_csv(metrics_csv, index=False)
    wide.to_csv(wide_csv, index=False)
    coverage.to_csv(cov_csv, index=False)
    paths["metrics_csv"] = metrics_csv
    paths["wide_csv"] = wide_csv
    paths["coverage_csv"] = cov_csv

    # Also copy key tables into deliverables for commit-friendly summary (may be large —
    # write coverage + validation only; long metrics stay gitignored under staged/parquet).
    deliver_cov = settings.deliverables_dir / "basic_dimensions_coverage.csv"
    coverage.to_csv(deliver_cov, index=False)
    paths["deliverables_coverage"] = deliver_cov

    val_path = settings.deliverables_dir / "basic_dimensions_validation.json"
    write_manifest_json(val_path, validation)
    paths["validation_json"] = val_path

    # Latest-available-per-metric snapshot for the 161 priority countries (commit-friendly)
    snap_path = settings.deliverables_dir / "basic_dimensions_latest_year.csv"
    try:
        priority = priority_ready_countries(settings)
        snap = _latest_available_snapshot(wide, priority)
        snap.to_csv(snap_path, index=False)
        paths["latest_year_csv"] = snap_path
    except Exception:  # noqa: BLE001
        pass

    # DuckDB registration
    con = duckdb.connect(str(settings.duckdb_path))
    try:
        con.execute(
            "CREATE OR REPLACE TABLE hefi_basic__dimensional_metrics_long AS "
            "SELECT * FROM read_parquet(?)",
            [str(metrics_pq)],
        )
        con.execute(
            "CREATE OR REPLACE TABLE hefi_basic__country_year_metrics AS "
            "SELECT * FROM read_parquet(?)",
            [str(wide_pq)],
        )
        con.execute(
            "CREATE OR REPLACE TABLE hefi_basic__coverage_by_dimension AS "
            "SELECT * FROM read_parquet(?)",
            [str(cov_pq)],
        )
    finally:
        con.close()
    paths["duckdb"] = settings.duckdb_path
    return paths


def _latest_available_snapshot(wide: pd.DataFrame, priority: pd.DataFrame) -> pd.DataFrame:
    """One row per priority country with latest non-null value per primary metric."""
    if wide is None or wide.empty:
        return priority.copy()
    w = wide[wide["geo_code"].isin(priority["geo_code"].astype(str))].copy()
    out = priority[
        [c for c in ("geo_code", "geo_name", "region", "income_group", "population") if c in priority.columns]
    ].copy()
    specs = [
        ("d1_best_value", "d1_best_value_formula_id", "d1_best_value_earnings_tier"),
        ("d2_surplus_proxy", "d2_surplus_proxy_formula_id", None),
        ("d3_employment_buffer", "d3_employment_buffer_formula_id", None),
        ("d4_time_freedom", "d4_time_freedom_formula_id", None),
        ("d5_gini", "d5_gini_formula_id", None),
    ]
    for val_col, fid_col, tier_col in specs:
        if val_col not in w.columns:
            continue
        cols = ["geo_code", "year", val_col] + [c for c in (fid_col, tier_col) if c and c in w.columns]
        sub = w.loc[w[val_col].notna(), cols].sort_values("year").groupby("geo_code", as_index=False).tail(1)
        sub = sub.rename(columns={"year": f"{val_col}_year"})
        out = out.merge(sub, on="geo_code", how="left")
    for col in (
        "d3_vulnerable_emp_share",
        "d3_wage_salaried_share",
        "d3_social_protection_coverage",
        "d5_income_share_bottom20",
        "d5_income_share_top10",
    ):
        if col not in w.columns:
            continue
        sub = (
            w.loc[w[col].notna(), ["geo_code", "year", col]]
            .sort_values("year")
            .groupby("geo_code", as_index=False)
            .tail(1)
            .rename(columns={"year": f"{col}_year"})
        )
        out = out.merge(sub, on="geo_code", how="left")
    if "population" in out.columns:
        out = out.sort_values("population", ascending=False)
    return out.reset_index(drop=True)


def coverage_summary(metrics: pd.DataFrame, ready: set[str]) -> pd.DataFrame:
    rows = []
    if metrics.empty:
        return pd.DataFrame(
            columns=[
                "dimension",
                "metric_id",
                "n_country_years",
                "n_countries",
                "n_priority_countries",
                "year_min",
                "year_max",
            ]
        )
    for (dim, mid), g in metrics.groupby(["dimension", "metric_id"]):
        geos = set(g["geo_code"].astype(str))
        rows.append(
            {
                "dimension": dim,
                "metric_id": mid,
                "n_country_years": int(len(g)),
                "n_countries": int(len(geos)),
                "n_priority_countries": int(len(geos & ready)),
                "year_min": int(g["year"].min()),
                "year_max": int(g["year"].max()),
                "role_mode": g["role"].mode().iloc[0] if len(g["role"].mode()) else "",
                "formula_ids": "|".join(sorted(g["formula_id"].astype(str).unique())),
            }
        )
    return pd.DataFrame(rows).sort_values(["dimension", "metric_id"])


def run_basic_dimensions(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or Settings()
    # Prefer Settings from loader if caller passed none without dirs
    if settings.__class__ is Settings and not (settings.deliverables_dir / "geography.csv").exists():
        from hefi.config import load_settings

        settings = load_settings()

    started = utc_now_iso()
    geo = load_geography(settings)
    countries = non_aggregate_iso3(geo)
    priority = priority_ready_countries(settings)
    ready = set(priority["geo_code"].astype(str))
    # Compute on Basic-ready priority list (161), not the full WB universe
    compute_universe = ready & countries

    d1 = compute_d1(settings, compute_universe)
    d2 = compute_d2(settings, compute_universe)
    d3 = compute_d3(settings, compute_universe)
    d4 = compute_d4(settings, compute_universe)
    d5 = compute_d5(settings, compute_universe)
    metrics = pd.concat([d1, d2, d3, d4, d5], ignore_index=True)
    wide = build_country_year_wide(metrics)
    coverage = coverage_summary(metrics, ready)
    validation = run_validation_gates(settings, metrics, wide, forbid_composite=True)

    paths = _write_outputs(
        settings, metrics=metrics, wide=wide, coverage=coverage, validation=validation
    )

    # Coverage of 161: countries with at least one primary metric in latest available sense
    primary_ids = {
        "labor_purchasing_power_best",
        "surplus_proxy_na",
        "employment_buffer",
        "time_freedom",
        "gini",
    }
    if not metrics.empty:
        primary = metrics[metrics["metric_id"].isin(primary_ids)]
        by_dim = {
            dim: sorted(set(primary.loc[primary["dimension"] == dim, "geo_code"].astype(str)) & ready)
            for dim in ("D1", "D2", "D3", "D4", "D5")
        }
        any_metric = sorted(set(metrics["geo_code"].astype(str)) & ready)
        all_five = set(by_dim["D1"]) & set(by_dim["D2"]) & set(by_dim["D3"]) & set(by_dim["D4"]) & set(
            by_dim["D5"]
        )
    else:
        by_dim = {d: [] for d in ("D1", "D2", "D3", "D4", "D5")}
        any_metric = []
        all_five = set()

    finished = utc_now_iso()
    summary: dict[str, Any] = {
        "run_id": f"basic-dim-{started.replace(':', '').replace('+', 'Z')}",
        "started_at": started,
        "finished_at": finished,
        "phase": "Phase2-Basic-dimensions",
        "composite": False,
        "h_ref": H_REF_PAID_HOURS,
        "n_priority_ready": len(ready),
        "n_compute_universe": len(compute_universe),
        "n_priority_with_any_metric": len(any_metric),
        "n_priority_with_all_five_dims": len(all_five),
        "coverage_by_dimension": {k: len(v) for k, v in by_dim.items()},
        "priority_missing_any": sorted(ready - set(any_metric))[:40],
        "validation_ok": validation.get("ok"),
        "validation_failures": validation.get("failures"),
        "formula_catalog": FORMULA_IDS,
        "artifacts": {k: str(v) for k, v in paths.items()},
        "n_metric_rows": int(len(metrics)),
        "n_wide_rows": int(len(wide)),
        "notes": [
            "Missing within a dimension remains NA; countries are not dropped from Basic set.",
            "D2 values carry national-accounts proxy disclaimer.",
            "D3 panels are not fused; no DSR/composite.",
            "No GDP used as disposable income.",
        ],
    }

    manifest = settings.data_dir / "manifests" / "basic_dimensions_latest.json"
    write_manifest_json(manifest, summary)
    paths["manifest"] = manifest

    append_download_log(
        settings.deliverables_dir,
        [
            {
                "run_id": summary["run_id"],
                "source_id": "hefi_basic_compute",
                "started_at": started,
                "finished_at": finished,
                "status": "ok" if validation.get("ok") else "validation_failed",
                "bytes_downloaded": "",
                "n_records": len(metrics),
                "url": "",
                "cache_hit": "",
                "error": json.dumps(validation.get("failures") or []),
                "notes": (
                    f"Basic D1-D5 only; priority_any={len(any_metric)}/{len(ready)}; "
                    f"all_five={len(all_five)}"
                ),
            }
        ],
    )

    summary["artifacts"]["manifest"] = str(manifest)
    return summary
