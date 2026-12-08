"""Orchestrate experimental HEFI composite trial outputs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from hefi.compute.composite import (
    COMPOSITE_DISPLAY_FORMULA_ID,
    COMPOSITE_FORMULA_ID,
    COMPOSITE_LABEL,
    PERCENT_SCALE_NOTE,
    assemble_composite,
    formula_catalog_for_composite,
    latest_all5_snapshot,
    normalize_dimensions,
    pick_headline_year,
    year_coverage,
)
from hefi.compute.formulas import D2_PROXY_DISCLAIMER
from hefi.compute.loaders import priority_ready_countries
from hefi.config import Settings
from hefi.deliverables.update import append_download_log, write_manifest_json
from hefi.utils.output import utc_now_iso

def _json_safe(obj: Any) -> Any:
    """Convert NaN/NA/Inf to None for strict JSON."""
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, float) and (np.isnan(obj) or np.isinf(obj)):
        return None
    try:
        if obj is pd.NA or (not isinstance(obj, (str, bytes, list, dict)) and pd.isna(obj)):
            return None
    except (TypeError, ValueError):
        pass
    return obj


KEEP_COLS = [
    "geo_code",
    "year",
    "d1_best_value",
    "d1_best_value_formula_id",
    "d1_best_value_role",
    "d1_best_value_earnings_tier",
    "d1_z",
    "d2_surplus_proxy",
    "d2_surplus_proxy_formula_id",
    "d2_surplus_proxy_role",
    "d2_surplus_proxy_disclaimer",
    "d2_z",
    "d3_employment_buffer",
    "d3_employment_buffer_formula_id",
    "d3_employment_buffer_role",
    "d3_z",
    "d4_time_freedom",
    "d4_time_freedom_formula_id",
    "d4_time_freedom_role",
    "d4_z",
    "d5_gini",
    "d5_gini_formula_id",
    "d5_gini_role",
    "d5_z",
    "n_dims_present",
    "present_dims",
    "missing_dims",
    "proxy_dims",
    "hefi_all5",
    "hefi_all5_100",
    "hefi_available",
    "hefi_available_100",
    "d1_100",
    "d2_100",
    "d3_100",
    "d4_100",
    "d5_100",
    "composite_formula_id",
    "display_formula_id",
    "display_scale",
    "display_scale_note",
    "composite_label",
    "experimental",
    "official_ranking",
    "weights",
    "normalization",
    "d2_disclaimer",
]


def _load_wide(settings: Settings) -> pd.DataFrame:
    pq = settings.parquet_dir / "hefi_basic" / "country_year_metrics.parquet"
    if pq.exists():
        return pd.read_parquet(pq)
    csv_path = settings.staged_dir / "hefi_basic" / "country_year_metrics.csv"
    if csv_path.exists():
        return pd.read_csv(csv_path)
    raise FileNotFoundError(
        "Basic country_year_metrics missing. Run `python -m hefi compute-basic` first."
    )


def _select_output_cols(df: pd.DataFrame) -> pd.DataFrame:
    cols = [c for c in KEEP_COLS if c in df.columns]
    extra = [c for c in df.columns if c not in cols and c.startswith(("d1_", "d2_", "d3_", "d4_", "d5_", "hefi_"))]
    return df[cols + extra].copy()


def _attach_geo(df: pd.DataFrame, priority: pd.DataFrame) -> pd.DataFrame:
    meta = priority[
        [c for c in ("geo_code", "geo_name", "region", "income_group", "population") if c in priority.columns]
    ].copy()
    meta["geo_code"] = meta["geo_code"].astype(str)
    out = meta.merge(df, on="geo_code", how="right")
    return out


def _write_outputs(
    settings: Settings,
    *,
    composite: pd.DataFrame,
    coverage: pd.DataFrame,
    headline: pd.DataFrame,
    latest_all5: pd.DataFrame,
    summary: dict[str, Any],
) -> dict[str, Path]:
    out_parquet = settings.parquet_dir / "hefi_composite_trial"
    out_csv = settings.staged_dir / "hefi_composite_trial"
    out_parquet.mkdir(parents=True, exist_ok=True)
    out_csv.mkdir(parents=True, exist_ok=True)
    settings.duckdb_path.parent.mkdir(parents=True, exist_ok=True)
    settings.deliverables_dir.mkdir(parents=True, exist_ok=True)

    paths: dict[str, Path] = {}

    long_pq = out_parquet / "composite_trial_country_year.parquet"
    cov_pq = out_parquet / "composite_trial_year_coverage.parquet"
    head_pq = out_parquet / "composite_trial_headline_year.parquet"
    latest_pq = out_parquet / "composite_trial_latest_all5.parquet"

    composite.to_parquet(long_pq, index=False)
    coverage.to_parquet(cov_pq, index=False)
    headline.to_parquet(head_pq, index=False)
    latest_all5.to_parquet(latest_pq, index=False)
    paths.update(
        {
            "composite_parquet": long_pq,
            "coverage_parquet": cov_pq,
            "headline_parquet": head_pq,
            "latest_all5_parquet": latest_pq,
        }
    )

    for name, frame in [
        ("composite_trial_country_year.csv", composite),
        ("composite_trial_year_coverage.csv", coverage),
        ("composite_trial_headline_year.csv", headline),
        ("composite_trial_latest_all5.csv", latest_all5),
    ]:
        p = out_csv / name
        frame.to_csv(p, index=False)
        paths[name.replace(".csv", "_csv")] = p

    # Commit-friendly deliverables (summaries). Full country-year stays staged/parquet (gitignored).
    ranking = pd.DataFrame()
    if headline is not None and not headline.empty and "hefi_all5_100" in headline.columns:
        ranking = headline.copy()
        if "rank" not in ranking.columns:
            ranking.insert(0, "rank", range(1, len(ranking) + 1))
        rank_cols = [
            c
            for c in (
                "rank",
                "geo_code",
                "geo_name",
                "year",
                "hefi_all5_100",
                "hefi_all5",
                "d1_100",
                "d2_100",
                "d3_100",
                "d4_100",
                "d5_100",
                "d1_z",
                "d2_z",
                "d3_z",
                "d4_z",
                "d5_z",
                "d1_best_value_earnings_tier",
                "d1_best_value_formula_id",
                "d2_surplus_proxy_formula_id",
                "d3_employment_buffer_formula_id",
                "d4_time_freedom_formula_id",
                "d5_gini_formula_id",
                "proxy_dims",
                "d2_disclaimer",
                "display_formula_id",
                "experimental",
                "official_ranking",
            )
            if c in ranking.columns
        ]
        ranking = ranking[rank_cols]

    deliver_map = {
        "composite_trial_year_coverage.csv": coverage,
        "composite_trial_headline_year.csv": headline,
        "composite_trial_latest_all5.csv": latest_all5,
        "composite_trial_ranking_100.csv": ranking,
    }
    for name, frame in deliver_map.items():
        if frame is None or (isinstance(frame, pd.DataFrame) and frame.empty and "ranking" in name):
            continue
        p = settings.deliverables_dir / name
        frame.to_csv(p, index=False)
        paths[f"deliverables_{name}"] = p
        if name == "composite_trial_ranking_100.csv":
            staged = out_csv / name
            frame.to_csv(staged, index=False)
            paths["ranking_100_csv"] = staged

    summary_path = settings.deliverables_dir / "composite_trial_summary.json"
    write_manifest_json(summary_path, summary)
    paths["summary_json"] = summary_path

    con = duckdb.connect(str(settings.duckdb_path))
    try:
        con.execute(
            "CREATE OR REPLACE TABLE hefi_composite_trial__country_year AS "
            "SELECT * FROM read_parquet(?)",
            [str(long_pq)],
        )
        con.execute(
            "CREATE OR REPLACE TABLE hefi_composite_trial__year_coverage AS "
            "SELECT * FROM read_parquet(?)",
            [str(cov_pq)],
        )
        con.execute(
            "CREATE OR REPLACE TABLE hefi_composite_trial__headline_year AS "
            "SELECT * FROM read_parquet(?)",
            [str(head_pq)],
        )
    finally:
        con.close()
    paths["duckdb"] = settings.duckdb_path
    return paths


def run_composite_trial(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or Settings()
    if settings.__class__ is Settings and not (settings.deliverables_dir / "geography.csv").exists():
        from hefi.config import load_settings

        settings = load_settings()

    started = utc_now_iso()
    priority = priority_ready_countries(settings)
    ready = set(priority["geo_code"].astype(str))
    wide = _load_wide(settings)

    normalized = normalize_dimensions(wide, priority_codes=ready, method="zscore")
    # Also attach min-max sensitivity columns (documented; not used in headline score)
    mm = normalize_dimensions(wide, priority_codes=ready, method="minmax")
    for spec_dim in ("d1", "d2", "d3", "d4", "d5"):
        col = f"{spec_dim}_minmax"
        if col in mm.columns:
            normalized[col] = mm[col]

    composite = assemble_composite(normalized)
    composite = _attach_geo(_select_output_cols(composite), priority)
    coverage = year_coverage(composite)
    headline_year = pick_headline_year(coverage)
    if headline_year is None:
        headline = pd.DataFrame()
    else:
        sort_col = "hefi_all5_100" if "hefi_all5_100" in composite.columns else "hefi_all5"
        headline = (
            composite.loc[
                (composite["year"] == headline_year) & composite["hefi_all5"].notna()
            ]
            .sort_values(["hefi_all5_100", "hefi_all5"], ascending=False)
            .reset_index(drop=True)
        )
        if sort_col in headline.columns:
            headline.insert(0, "rank", range(1, len(headline) + 1))
    latest_all5 = latest_all5_snapshot(composite)
    if not latest_all5.empty and "hefi_all5_100" in latest_all5.columns:
        latest_all5 = latest_all5.sort_values(
            ["hefi_all5_100", "hefi_all5"], ascending=False
        ).reset_index(drop=True)

    finished = utc_now_iso()
    sample_cols = [
        c
        for c in (
            "rank",
            "geo_code",
            "geo_name",
            "hefi_all5_100",
            "hefi_all5",
            "d1_100",
            "d2_100",
            "d3_100",
            "d4_100",
            "d5_100",
            "hefi_available",
            "n_dims_present",
            "missing_dims",
            "proxy_dims",
            "d1_best_value_earnings_tier",
        )
        if c in (headline.columns if not headline.empty else composite.columns)
    ]
    def _sample(frame: pd.DataFrame) -> list[dict[str, Any]]:
        cols = [c for c in sample_cols if c in frame.columns]
        return frame[cols].to_dict(orient="records")

    top5 = _sample(headline.head(5)) if not headline.empty else []
    bottom5 = _sample(headline.tail(5).iloc[::-1]) if not headline.empty else []

    # Available-dims sensitivity: last year with all5>0, keep n_dims_present >= 4 only
    avail_year = None
    avail_panel = pd.DataFrame()
    if not coverage.empty and (coverage["n_all5"] > 0).any():
        avail_year = int(coverage.loc[coverage["n_all5"] > 0, "year"].max())
        avail_sort = (
            "hefi_available_100"
            if "hefi_available_100" in composite.columns
            else "hefi_available"
        )
        avail_panel = composite.loc[
            (composite["year"] == avail_year) & (composite["n_dims_present"] >= 4)
        ].sort_values(avail_sort, ascending=False)
    avail_top5 = _sample(avail_panel.head(5)) if not avail_panel.empty else []
    avail_bottom5 = (
        _sample(avail_panel.tail(5).iloc[::-1]) if not avail_panel.empty else []
    )

    summary: dict[str, Any] = {
        "run_id": f"composite-trial-{started.replace(':', '').replace('+', 'Z')}",
        "started_at": started,
        "finished_at": finished,
        "phase": "Phase2-Basic-experimental-composite-trial",
        "experimental": True,
        "official_ranking": False,
        "label": COMPOSITE_LABEL,
        "composite_formula_id": COMPOSITE_FORMULA_ID,
        "display_formula_id": COMPOSITE_DISPLAY_FORMULA_ID,
        "user_override_note": (
            "User requested equal-weight experimental composite trial on 2026-12-08 "
            "(Asia/Shanghai), overriding Phase 2 default 'no composite'. "
            "Follow-up: display scores on 0–100 scale (百分制)."
        ),
        "normalization": {
            "method": "z-score",
            "scope": "within calendar year across priority-ready non-aggregate countries",
            "d1_special": "within year AND within earnings_tier (hourly/monthly/oecd_annual)",
            "d5_orientation": "lower Gini is better → values negated before z-score",
            "min_peers": 3,
            "sensitivity": "raw dim min-max columns (*_minmax) retained; not headline",
            "display_0_100": PERCENT_SCALE_NOTE,
        },
        "display_scale": {
            "method": "within_year_minmax_of_hefi_all5_among_all5_cohort",
            "range": [0, 100],
            "preserves_hefi_all5_order": True,
            "dimension_scores": (
                "d1_100…d5_100 = min–max of each dim z within same all-5 cohort/year × 100"
            ),
            "why_not_percentile": (
                "Percentile×100 also preserves order but compresses gaps; "
                "cohort min–max keeps relative spacing of hefi_all5 and maps clearly to 0–100."
            ),
        },
        "weights": {
            "all5": "equal 1/5 when all five dimension z-scores present",
            "available": "equal 1/n over present dims only; missing never zero-filled",
        },
        "missing_dimension_policy": {
            "preferred": "hefi_all5 requires all 5 dims else NA",
            "variant": "hefi_available reports mean of available dims with n_dims_present/missing_dims",
        },
        "d2_disclaimer": D2_PROXY_DISCLAIMER,
        "n_priority_ready": len(ready),
        "headline_year": headline_year,
        "n_all5_in_headline_year": int(len(headline)),
        "n_countries_with_any_all5_year": int(latest_all5["geo_code"].nunique())
        if not latest_all5.empty
        else 0,
        "coverage_vs_161": {
            "priority_ready": 161,
            "headline_year_all5": int(len(headline)),
            "any_year_all5": int(latest_all5["geo_code"].nunique()) if not latest_all5.empty else 0,
        },
        "top5_headline_all5": top5,
        "bottom5_headline_all5": bottom5,
        "available_dims_sensitivity": {
            "year": avail_year,
            "min_dims": 4,
            "n_countries": int(len(avail_panel)),
            "top5": avail_top5,
            "bottom5": avail_bottom5,
            "note": (
                "Mean of present z-scores only; countries with <4 dims excluded here. "
                "Do not treat as official ranking; 1–2 dim scores are especially unstable."
            ),
        },
        "year_coverage": coverage.to_dict(orient="records"),
        "formula_catalog": formula_catalog_for_composite(),
        "caveats": [
            "EXPERIMENTAL — not an official HEFI ranking or league table.",
            "0–100 scores are relative to the same-year all-5 cohort (min=0, max=100), not absolute capability.",
            "D1 earnings tiers are not unit-comparable; D1 z uses within-tier peers only.",
            "D2 is a national-accounts surplus proxy, not household disposable surplus.",
            "D3 uses employment buffer only (quality/safety-net panels not fused; no DSR).",
            "Same-year requirement means latest calendar years often lack D2/D5 jointly.",
            "Equal weights are a trial default, not an endorsed preference scheme.",
        ],
    }

    summary = _json_safe(summary)
    paths = _write_outputs(
        settings,
        composite=composite,
        coverage=coverage,
        headline=headline,
        latest_all5=latest_all5,
        summary=summary,
    )
    if not avail_panel.empty:
        avail_path = settings.deliverables_dir / "composite_trial_available_n4plus.csv"
        avail_panel.to_csv(avail_path, index=False)
        paths["deliverables_available_n4plus"] = avail_path
        staged_avail = settings.staged_dir / "hefi_composite_trial" / "composite_trial_available_n4plus.csv"
        staged_avail.parent.mkdir(parents=True, exist_ok=True)
        avail_panel.to_csv(staged_avail, index=False)
    summary["artifacts"] = {k: str(v) for k, v in paths.items()}

    manifest = settings.data_dir / "manifests" / "composite_trial_latest.json"
    write_manifest_json(manifest, summary)
    paths["manifest"] = manifest
    summary["artifacts"]["manifest"] = str(manifest)

    append_download_log(
        settings.deliverables_dir,
        [
            {
                "run_id": summary["run_id"],
                "source_id": "hefi_composite_trial",
                "started_at": started,
                "finished_at": finished,
                "status": "ok",
                "bytes_downloaded": "",
                "n_records": len(composite),
                "url": "",
                "cache_hit": "",
                "error": "",
                "notes": (
                    f"EXPERIMENTAL equal-weight composite; headline_year={headline_year}; "
                    f"all5={len(headline)}/{len(ready)}; not official ranking"
                ),
            }
        ],
    )
    return summary
