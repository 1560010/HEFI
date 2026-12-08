"""Experimental equal-weight HEFI composite trial (not an official ranking).

User override (2026-12-08 Asia/Shanghai): trial composite despite Phase 2 default
"no composite". Outputs must stay labeled experimental / not official.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from hefi.compute.formulas import D2_PROXY_DISCLAIMER, FORMULA_IDS  # re-exported for callers

# Primary Basic dimensions entering the trial composite (D3 quality/net not fused).
DIM_SPECS: list[dict[str, Any]] = [
    {
        "dim": "D1",
        "raw_col": "d1_best_value",
        "z_col": "d1_z",
        "direction": "higher_better",
        "formula_col": "d1_best_value_formula_id",
        "role_col": "d1_best_value_role",
        "tier_col": "d1_best_value_earnings_tier",
        # D1 tiers are not unit-comparable — z-score within year AND earnings_tier.
        "group_by_tier": True,
    },
    {
        "dim": "D2",
        "raw_col": "d2_surplus_proxy",
        "z_col": "d2_z",
        "direction": "higher_better",
        "formula_col": "d2_surplus_proxy_formula_id",
        "role_col": "d2_surplus_proxy_role",
        "disclaimer_col": "d2_surplus_proxy_disclaimer",
        "group_by_tier": False,
    },
    {
        "dim": "D3",
        "raw_col": "d3_employment_buffer",
        "z_col": "d3_z",
        "direction": "higher_better",
        "formula_col": "d3_employment_buffer_formula_id",
        "role_col": "d3_employment_buffer_role",
        "group_by_tier": False,
    },
    {
        "dim": "D4",
        "raw_col": "d4_time_freedom",
        "z_col": "d4_z",
        "direction": "higher_better",
        "formula_col": "d4_time_freedom_formula_id",
        "role_col": "d4_time_freedom_role",
        "group_by_tier": False,
    },
    {
        "dim": "D5",
        "raw_col": "d5_gini",
        "z_col": "d5_z",
        "direction": "lower_better",  # invert before z-score
        "formula_col": "d5_gini_formula_id",
        "role_col": "d5_gini_role",
        "group_by_tier": False,
    },
]

COMPOSITE_FORMULA_ID = "HEFI-EQ-TRIAL-Z"
COMPOSITE_DISPLAY_FORMULA_ID = "HEFI-EQ-TRIAL-Z100"
COMPOSITE_LABEL = "experimental_equal_weight_zscore_trial"
MIN_GROUP_N = 3  # minimum peers to compute a within-group z-score
PERCENT_SCALE_NOTE = (
    "Display 0–100: within-year min–max of hefi_all5 among same-year all-5 countries "
    "mapped to [0,100] (strictly order-preserving vs hefi_all5). "
    "Dimension d*_100 use the same all-5 cohort/year min–max of each dimension z."
)


def _oriented_values(series: pd.Series, direction: str) -> pd.Series:
    """Orient so higher = better before standardization."""
    if direction == "higher_better":
        return series.astype(float)
    if direction == "lower_better":
        return -series.astype(float)
    raise ValueError(f"unknown direction: {direction}")


def _zscore(series: pd.Series) -> pd.Series:
    """Sample z-score; NA if too few peers or zero variance."""
    s = series.astype(float)
    n = int(s.notna().sum())
    if n < MIN_GROUP_N:
        return pd.Series(np.nan, index=s.index, dtype=float)
    mu = s.mean()
    sigma = s.std(ddof=1)
    if sigma is None or not np.isfinite(sigma) or sigma == 0:
        return pd.Series(np.nan, index=s.index, dtype=float)
    return (s - mu) / sigma


def _minmax(series: pd.Series) -> pd.Series:
    """Min-max to [0,1] for documentation/sensitivity; NA if degenerate."""
    s = series.astype(float)
    n = int(s.notna().sum())
    if n < MIN_GROUP_N:
        return pd.Series(np.nan, index=s.index, dtype=float)
    lo, hi = s.min(), s.max()
    if hi == lo or not np.isfinite(lo) or not np.isfinite(hi):
        return pd.Series(np.nan, index=s.index, dtype=float)
    return (s - lo) / (hi - lo)


def normalize_dimensions(
    wide: pd.DataFrame,
    *,
    priority_codes: set[str],
    method: str = "zscore",
) -> pd.DataFrame:
    """Add per-dimension normalized columns (within year; D1 also within earnings tier).

    Missing raw values stay NA — never zero-filled into the composite.
    """
    if wide is None or wide.empty:
        return pd.DataFrame()

    df = wide[wide["geo_code"].astype(str).isin(priority_codes)].copy()
    df["year"] = pd.to_numeric(df["year"], errors="coerce").astype("Int64")
    df = df.dropna(subset=["year"]).copy()
    df["year"] = df["year"].astype(int)
    df["geo_code"] = df["geo_code"].astype(str)

    for spec in DIM_SPECS:
        raw = spec["raw_col"]
        z_col = spec["z_col"] if method == "zscore" else f"{spec['dim'].lower()}_minmax"
        if raw not in df.columns:
            df[z_col] = np.nan
            continue
        oriented = _oriented_values(df[raw], spec["direction"])
        out = pd.Series(np.nan, index=df.index, dtype=float)
        if spec.get("group_by_tier"):
            tier_col = spec.get("tier_col")
            if not tier_col or tier_col not in df.columns:
                df[z_col] = np.nan
                continue
            tier = df[tier_col].fillna("").astype(str)
            for (year, t), idx in df.groupby([df["year"], tier]).groups.items():
                if not t:
                    continue
                vals = oriented.loc[idx]
                out.loc[idx] = (
                    _zscore(vals) if method == "zscore" else _minmax(vals)
                ).to_numpy()
        else:
            for year, idx in df.groupby("year").groups.items():
                vals = oriented.loc[idx]
                out.loc[idx] = (
                    _zscore(vals) if method == "zscore" else _minmax(vals)
                ).to_numpy()
        df[z_col] = out

    return df


def assemble_composite(normalized: pd.DataFrame) -> pd.DataFrame:
    """Build all-5 and available-dims equal-weight composites from normalized dims.

    Missing-dimension policy
    ------------------------
    - ``hefi_all5``: require all five dimension z-scores; else NA (preferred / primary).
    - ``hefi_available``: mean of present z-scores only; never treat missing as 0;
      always carry ``n_dims_present`` and ``missing_dims``.
    """
    if normalized is None or normalized.empty:
        return pd.DataFrame()

    df = normalized.copy()
    z_cols = [s["z_col"] for s in DIM_SPECS]
    for c in z_cols:
        if c not in df.columns:
            df[c] = np.nan

    z_mat = df[z_cols]
    present = z_mat.notna()
    df["n_dims_present"] = present.sum(axis=1).astype(int)
    dim_names = [s["dim"] for s in DIM_SPECS]
    df["missing_dims"] = [
        "|".join(dim_names[i] for i, ok in enumerate(row) if not ok)
        for row in present.to_numpy()
    ]
    df["present_dims"] = [
        "|".join(dim_names[i] for i, ok in enumerate(row) if ok)
        for row in present.to_numpy()
    ]

    # Available-dims mean: divide by count of present only (no zero-fill).
    with np.errstate(invalid="ignore"):
        row_sum = z_mat.sum(axis=1, min_count=1)
        df["hefi_available"] = row_sum / df["n_dims_present"].replace(0, np.nan)

    all5_mask = df["n_dims_present"] == 5
    df["hefi_all5"] = np.where(all5_mask, df["hefi_available"], np.nan)

    df["composite_formula_id"] = COMPOSITE_FORMULA_ID
    df["composite_label"] = COMPOSITE_LABEL
    df["experimental"] = True
    df["official_ranking"] = False
    df["weights"] = "equal_1/5_when_all_present|equal_1/n_when_available_variant"
    df["normalization"] = (
        "zscore_within_year; D1 also within earnings_tier; "
        "D5 inverted (lower Gini → higher freedom); min peers="
        f"{MIN_GROUP_N}"
    )
    df["d2_disclaimer"] = D2_PROXY_DISCLAIMER
    # Ensure disclaimer column exists even if wide lacked it
    has_d2 = (
        df["d2_surplus_proxy"].notna()
        if "d2_surplus_proxy" in df.columns
        else pd.Series(False, index=df.index)
    )
    if "d2_surplus_proxy_disclaimer" in df.columns:
        df["d2_surplus_proxy_disclaimer"] = df["d2_surplus_proxy_disclaimer"].where(
            ~has_d2 | df["d2_surplus_proxy_disclaimer"].astype(str).str.len().gt(0),
            D2_PROXY_DISCLAIMER,
        )
        df.loc[has_d2 & df["d2_surplus_proxy_disclaimer"].isna(), "d2_surplus_proxy_disclaimer"] = (
            D2_PROXY_DISCLAIMER
        )
        df.loc[
            has_d2 & (df["d2_surplus_proxy_disclaimer"].astype(str).str.len() == 0),
            "d2_surplus_proxy_disclaimer",
        ] = D2_PROXY_DISCLAIMER
    else:
        df["d2_surplus_proxy_disclaimer"] = np.where(has_d2, D2_PROXY_DISCLAIMER, "")

    # Proxy flag roll-up
    def _proxy_flags(row: pd.Series) -> str:
        flags = []
        for s in DIM_SPECS:
            raw = s["raw_col"]
            rc = s.get("role_col")
            if raw in row.index and pd.notna(row.get(raw)):
                role = str(row.get(rc, "") or "") if rc else ""
                if role == "proxy" or (s["dim"] == "D2" and not role):
                    flags.append(s["dim"])
        return "|".join(flags)

    df["proxy_dims"] = df.apply(_proxy_flags, axis=1)

    return apply_percent_scale(df)


def apply_percent_scale(composite: pd.DataFrame) -> pd.DataFrame:
    """Map composite + dim z-scores to easy-to-read 0–100 display scores.

    Method (chosen for stable relative order vs ``hefi_all5``)
    ---------------------------------------------------------
    Within each calendar year, among countries with non-null ``hefi_all5``
    (same-year all-5 cohort):

    - ``hefi_all5_100`` = 100 × min–max(``hefi_all5``) → [0, 100]
      (monotonic in ``hefi_all5``; bottom of cohort = 0, top = 100).
    - ``d1_100``…``d5_100`` = 100 × min–max of each dimension z in the
      **same** all-5 cohort/year (not the full priority set).

    Countries without all-5 stay NA on these display columns (no zero-fill).
    ``hefi_available_100`` is a secondary display: min–max of ``hefi_available``
    among rows with ≥1 present dim in that year (not used for headline ranking).
    """
    if composite is None or composite.empty:
        return composite

    df = composite.copy()
    for col in (
        "hefi_all5_100",
        "hefi_available_100",
        "d1_100",
        "d2_100",
        "d3_100",
        "d4_100",
        "d5_100",
    ):
        df[col] = np.nan

    z_cols = [s["z_col"] for s in DIM_SPECS]
    pct_cols = ["d1_100", "d2_100", "d3_100", "d4_100", "d5_100"]

    for year, idx in df.groupby("year").groups.items():
        year_idx = list(idx)
        all5_mask = df.loc[year_idx, "hefi_all5"].notna()
        all5_idx = [year_idx[i] for i, ok in enumerate(all5_mask.to_numpy()) if ok]
        if len(all5_idx) >= 2:
            s = df.loc[all5_idx, "hefi_all5"].astype(float)
            lo, hi = float(s.min()), float(s.max())
            if hi > lo and np.isfinite(lo) and np.isfinite(hi):
                df.loc[all5_idx, "hefi_all5_100"] = 100.0 * (s - lo) / (hi - lo)
            for z_col, p_col in zip(z_cols, pct_cols):
                if z_col not in df.columns:
                    continue
                zs = df.loc[all5_idx, z_col].astype(float)
                zlo, zhi = float(zs.min()), float(zs.max())
                if zhi > zlo and np.isfinite(zlo) and np.isfinite(zhi):
                    df.loc[all5_idx, p_col] = 100.0 * (zs - zlo) / (zhi - zlo)

        avail_mask = df.loc[year_idx, "hefi_available"].notna()
        avail_idx = [year_idx[i] for i, ok in enumerate(avail_mask.to_numpy()) if ok]
        if len(avail_idx) >= 2:
            a = df.loc[avail_idx, "hefi_available"].astype(float)
            alo, ahi = float(a.min()), float(a.max())
            if ahi > alo and np.isfinite(alo) and np.isfinite(ahi):
                df.loc[avail_idx, "hefi_available_100"] = 100.0 * (a - alo) / (ahi - alo)

    df["display_scale"] = "0_100_minmax_all5_cohort"
    df["display_formula_id"] = COMPOSITE_DISPLAY_FORMULA_ID
    df["display_scale_note"] = PERCENT_SCALE_NOTE
    # Keep internal z-mean; headline ranking uses hefi_all5_100 (same order).
    df["normalization"] = (
        str(df["normalization"].iloc[0]) + "; " + PERCENT_SCALE_NOTE
        if "normalization" in df.columns and len(df)
        else PERCENT_SCALE_NOTE
    )
    return df


def year_coverage(composite: pd.DataFrame) -> pd.DataFrame:
    """Count priority countries with all-5 / available composites by year."""
    if composite is None or composite.empty:
        return pd.DataFrame(
            columns=[
                "year",
                "n_all5",
                "n_available_ge1",
                "n_available_ge3",
                "n_rows",
            ]
        )
    rows = []
    for year, g in composite.groupby("year"):
        rows.append(
            {
                "year": int(year),
                "n_all5": int(g["hefi_all5"].notna().sum()),
                "n_available_ge1": int((g["n_dims_present"] >= 1).sum()),
                "n_available_ge3": int((g["n_dims_present"] >= 3).sum()),
                "n_rows": int(len(g)),
            }
        )
    return pd.DataFrame(rows).sort_values("year").reset_index(drop=True)


def pick_headline_year(coverage: pd.DataFrame) -> int | None:
    """Latest year that maximizes all-5 coverage (ties → later year)."""
    if coverage is None or coverage.empty:
        return None
    c = coverage[coverage["n_all5"] > 0]
    if c.empty:
        return None
    max_n = int(c["n_all5"].max())
    c = c[c["n_all5"] == max_n]
    return int(c["year"].max())


def latest_all5_snapshot(composite: pd.DataFrame) -> pd.DataFrame:
    """One row per country: latest year with non-null hefi_all5."""
    if composite is None or composite.empty or "hefi_all5" not in composite.columns:
        return pd.DataFrame()
    sub = composite.loc[composite["hefi_all5"].notna()].copy()
    if sub.empty:
        return sub
    return (
        sub.sort_values("year")
        .groupby("geo_code", as_index=False)
        .tail(1)
        .sort_values("hefi_all5", ascending=False)
        .reset_index(drop=True)
    )


def formula_catalog_for_composite() -> dict[str, Any]:
    return {
        COMPOSITE_FORMULA_ID: {
            "name": "ExperimentalEqualWeightZScoreTrial",
            "expression": (
                "mean(z_D1, z_D2, z_D3_emp, z_D4, z_D5_inverted) with equal weights; "
                "all5 requires 5 present else NA; available = mean of present only"
            ),
            "level": "Basic-experimental",
            "official": False,
            "inputs": {s["dim"]: FORMULA_IDS.get(_formula_for_dim(s["dim"]), {}) for s in DIM_SPECS},
            "d2_disclaimer": D2_PROXY_DISCLAIMER,
        },
        COMPOSITE_DISPLAY_FORMULA_ID: {
            "name": "ExperimentalEqualWeightZScoreTrial_0_100",
            "expression": (
                "hefi_all5_100 = 100 * minmax(hefi_all5) within year among all-5 countries; "
                "d*_100 = 100 * minmax(d*_z) in the same all-5 cohort/year"
            ),
            "level": "Basic-experimental-display",
            "official": False,
            "preserves_hefi_all5_order": True,
            "note": PERCENT_SCALE_NOTE,
            "d2_disclaimer": D2_PROXY_DISCLAIMER,
        },
    }


def _formula_for_dim(dim: str) -> str:
    return {
        "D1": "D1-A",  # catalog pointer; actual row keeps best-tier formula_id
        "D2": "D2-B",
        "D3": "D3-EMP",
        "D4": "D4-A",
        "D5": "D5-B",
    }[dim]
