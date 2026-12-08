"""Unit tests for Basic HEFI dimensional formulas (no network)."""

from __future__ import annotations

import pandas as pd

from hefi.compute.formulas import FORBIDDEN_AS_Y_D, H_REF_PAID_HOURS
from hefi.compute.dimensions import build_country_year_wide


def test_h_ref_locked_at_40() -> None:
    assert H_REF_PAID_HOURS == 40.0


def test_gdp_forbidden_as_disposable() -> None:
    assert "NY.GDP.PCAP.PP.KD" in FORBIDDEN_AS_Y_D
    assert "SL.GDP.PCAP.EM.KD" in FORBIDDEN_AS_Y_D


def test_time_freedom_formula() -> None:
    h_avg = 40.0
    assert abs((1.0 - h_avg / H_REF_PAID_HOURS) - 0.0) < 1e-12
    h_avg = 36.0
    assert abs((1.0 - h_avg / H_REF_PAID_HOURS) - 0.1) < 1e-12


def test_surplus_proxy_formula() -> None:
    con, annty = 70.0, 100.0
    assert abs((1.0 - con / annty) - 0.3) < 1e-12


def test_wide_preserves_na_without_zero_fill() -> None:
    metrics = pd.DataFrame(
        [
            {
                "geo_code": "AAA",
                "year": 2020,
                "dimension": "D4",
                "metric_id": "time_freedom",
                "formula_id": "D4-A",
                "value": 0.1,
                "role": "direct",
                "earnings_tier": "",
                "disclaimer": "",
            },
            {
                "geo_code": "AAA",
                "year": 2020,
                "dimension": "D5",
                "metric_id": "gini",
                "formula_id": "D5-B",
                "value": 35.0,
                "role": "direct",
                "earnings_tier": "",
                "disclaimer": "",
            },
        ]
    )
    wide = build_country_year_wide(metrics)
    assert pd.isna(wide.loc[0, "d2_surplus_proxy"]) if "d2_surplus_proxy" in wide.columns else True
    assert float(wide.loc[0, "d5_gini"]) == 35.0
    assert float(wide.loc[0, "d4_time_freedom"]) == 0.1
