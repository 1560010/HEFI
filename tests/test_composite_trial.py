"""Unit tests for experimental equal-weight composite trial."""

from __future__ import annotations

import numpy as np
import pandas as pd

from hefi.compute.composite import (
    assemble_composite,
    normalize_dimensions,
    pick_headline_year,
    year_coverage,
)
from hefi.compute.formulas import D2_PROXY_DISCLAIMER


def _toy_wide() -> pd.DataFrame:
    rows = []
    # Year 2020: 4 countries, all dims; D1 two tiers
    for i, (geo, tier, d1, d2, d3, d4, d5) in enumerate(
        [
            ("AAA", "hourly", 1.0, 0.2, 0.9, 0.1, 30.0),
            ("BBB", "hourly", 2.0, 0.3, 0.95, 0.05, 40.0),
            ("CCC", "hourly", 3.0, 0.1, 0.85, 0.0, 35.0),
            ("DDD", "oecd_annual", 50000.0, 0.25, 0.92, 0.2, 25.0),
            ("EEE", "oecd_annual", 60000.0, 0.15, 0.88, 0.15, 45.0),
            ("FFF", "oecd_annual", 70000.0, 0.35, 0.97, 0.25, 20.0),
        ]
    ):
        rows.append(
            {
                "geo_code": geo,
                "year": 2020,
                "d1_best_value": d1,
                "d1_best_value_formula_id": "D1-A" if tier == "hourly" else "D1-C",
                "d1_best_value_role": "direct",
                "d1_best_value_earnings_tier": tier,
                "d2_surplus_proxy": d2,
                "d2_surplus_proxy_formula_id": "D2-B",
                "d2_surplus_proxy_role": "proxy",
                "d2_surplus_proxy_disclaimer": D2_PROXY_DISCLAIMER,
                "d3_employment_buffer": d3,
                "d3_employment_buffer_formula_id": "D3-EMP",
                "d3_employment_buffer_role": "direct",
                "d4_time_freedom": d4,
                "d4_time_freedom_formula_id": "D4-A",
                "d4_time_freedom_role": "direct",
                "d5_gini": d5,
                "d5_gini_formula_id": "D5-B",
                "d5_gini_role": "direct",
            }
        )
    # Year 2021: GGG missing D5 → all5 NA, available present
    rows.append(
        {
            "geo_code": "GGG",
            "year": 2021,
            "d1_best_value": 1.5,
            "d1_best_value_formula_id": "D1-A",
            "d1_best_value_role": "direct",
            "d1_best_value_earnings_tier": "hourly",
            "d2_surplus_proxy": 0.2,
            "d2_surplus_proxy_formula_id": "D2-B",
            "d2_surplus_proxy_role": "proxy",
            "d2_surplus_proxy_disclaimer": D2_PROXY_DISCLAIMER,
            "d3_employment_buffer": 0.9,
            "d3_employment_buffer_formula_id": "D3-EMP",
            "d3_employment_buffer_role": "direct",
            "d4_time_freedom": 0.1,
            "d4_time_freedom_formula_id": "D4-A",
            "d4_time_freedom_role": "direct",
            "d5_gini": np.nan,
            "d5_gini_formula_id": "",
            "d5_gini_role": "",
        }
    )
    # peers for 2021 so D1/D2/D3/D4 can z-score
    for geo, d1 in [("HHH", 2.0), ("III", 2.5)]:
        rows.append(
            {
                "geo_code": geo,
                "year": 2021,
                "d1_best_value": d1,
                "d1_best_value_formula_id": "D1-A",
                "d1_best_value_role": "direct",
                "d1_best_value_earnings_tier": "hourly",
                "d2_surplus_proxy": 0.25,
                "d2_surplus_proxy_formula_id": "D2-B",
                "d2_surplus_proxy_role": "proxy",
                "d2_surplus_proxy_disclaimer": D2_PROXY_DISCLAIMER,
                "d3_employment_buffer": 0.91,
                "d3_employment_buffer_formula_id": "D3-EMP",
                "d3_employment_buffer_role": "direct",
                "d4_time_freedom": 0.12,
                "d4_time_freedom_formula_id": "D4-A",
                "d4_time_freedom_role": "direct",
                "d5_gini": 33.0,
                "d5_gini_formula_id": "D5-B",
                "d5_gini_role": "direct",
            }
        )
    return pd.DataFrame(rows)


def test_missing_dim_not_zero_filled_into_all5() -> None:
    wide = _toy_wide()
    ready = set(wide["geo_code"])
    norm = normalize_dimensions(wide, priority_codes=ready)
    out = assemble_composite(norm)
    ggg = out[(out["geo_code"] == "GGG") & (out["year"] == 2021)].iloc[0]
    assert pd.isna(ggg["hefi_all5"])
    assert ggg["n_dims_present"] == 4
    assert "D5" in str(ggg["missing_dims"])
    assert pd.notna(ggg["hefi_available"])


def test_equal_weight_all5_is_mean_of_five_z() -> None:
    wide = _toy_wide()
    ready = set(wide["geo_code"])
    out = assemble_composite(normalize_dimensions(wide, priority_codes=ready))
    row = out[(out["geo_code"] == "AAA") & (out["year"] == 2020)].iloc[0]
    expected = np.mean([row["d1_z"], row["d2_z"], row["d3_z"], row["d4_z"], row["d5_z"]])
    assert abs(row["hefi_all5"] - expected) < 1e-9


def test_d5_lower_gini_gets_higher_z() -> None:
    wide = _toy_wide()
    ready = set(wide["geo_code"])
    out = assemble_composite(normalize_dimensions(wide, priority_codes=ready))
    low = out[(out["geo_code"] == "FFF") & (out["year"] == 2020)].iloc[0]  # gini 20
    high = out[(out["geo_code"] == "EEE") & (out["year"] == 2020)].iloc[0]  # gini 45
    assert low["d5_z"] > high["d5_z"]


def test_d2_disclaimer_preserved() -> None:
    wide = _toy_wide()
    out = assemble_composite(normalize_dimensions(wide, priority_codes=set(wide["geo_code"])))
    assert out["d2_disclaimer"].iloc[0] == D2_PROXY_DISCLAIMER
    assert "D2" in out.loc[out["d2_surplus_proxy"].notna(), "proxy_dims"].iloc[0]


def test_headline_year_prefers_max_all5_then_latest() -> None:
    cov = pd.DataFrame(
        [
            {"year": 2019, "n_all5": 10, "n_available_ge1": 20, "n_available_ge3": 15, "n_rows": 20},
            {"year": 2020, "n_all5": 12, "n_available_ge1": 20, "n_available_ge3": 15, "n_rows": 20},
            {"year": 2021, "n_all5": 12, "n_available_ge1": 20, "n_available_ge3": 15, "n_rows": 20},
        ]
    )
    assert pick_headline_year(cov) == 2021
    assert year_coverage(assemble_composite(normalize_dimensions(_toy_wide(), priority_codes=set(_toy_wide()["geo_code"]))))["n_all5"].sum() >= 1


def test_percent_scale_preserves_all5_order_and_bounds() -> None:
    wide = _toy_wide()
    out = assemble_composite(normalize_dimensions(wide, priority_codes=set(wide["geo_code"])))
    y2020 = out[(out["year"] == 2020) & out["hefi_all5"].notna()].copy()
    assert y2020["hefi_all5_100"].notna().all()
    assert abs(float(y2020["hefi_all5_100"].min()) - 0.0) < 1e-9
    assert abs(float(y2020["hefi_all5_100"].max()) - 100.0) < 1e-9
    # Order of hefi_all5_100 matches hefi_all5
    by_z = y2020.sort_values("hefi_all5", ascending=False)["geo_code"].tolist()
    by_100 = y2020.sort_values("hefi_all5_100", ascending=False)["geo_code"].tolist()
    assert by_z == by_100
    # Dim 0–100 only on all-5 rows; missing all5 stays NA
    ggg = out[(out["geo_code"] == "GGG") & (out["year"] == 2021)].iloc[0]
    assert pd.isna(ggg["hefi_all5_100"])
    assert pd.isna(ggg["d1_100"])
    assert y2020["d1_100"].notna().all()
    assert abs(float(y2020["d5_100"].min()) - 0.0) < 1e-9
    assert abs(float(y2020["d5_100"].max()) - 100.0) < 1e-9
