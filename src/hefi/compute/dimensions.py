"""Basic HEFI D1–D5 metric computation (modular; no composite)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from hefi.compute.formulas import (
    D2_PROXY_DISCLAIMER,
    FORMULA_IDS,
    H_REF_PAID_HOURS,
)
from hefi.compute.loaders import (
    load_ilo_indicator,
    load_oecd_avg_wage,
    load_wdi_indicator,
    series_to_panel,
)
from hefi.config import Settings
from hefi.utils.output import utc_now_iso


def _empty_metric_frame() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "geo_code",
            "year",
            "dimension",
            "metric_id",
            "formula_id",
            "value",
            "unit",
            "role",
            "level",
            "earnings_tier",
            "panel",
            "disclaimer",
            "input_sources",
            "input_indicator_codes",
            "download_time",
            "url",
            "definition",
            "notes",
        ]
    )


def _metric_rows(rows: list[dict[str, Any]]) -> pd.DataFrame:
    if not rows:
        return _empty_metric_frame()
    return pd.DataFrame(rows)


def compute_d1(settings: Settings, countries: set[str]) -> pd.DataFrame:
    """Best-available earnings tier: hourly > monthly > OECD annual."""
    cpi = load_wdi_indicator(settings, "FP.CPI.TOTL")
    cpi = cpi[cpi["geo_code"].isin(countries)]
    cpi_p = series_to_panel(cpi, "cpi")

    hourly = load_ilo_indicator(settings, "EAR_EHRA_SEX_NB_A", sex="SEX_T")
    hourly = hourly[hourly["geo_code"].isin(countries)]
    monthly = load_ilo_indicator(settings, "EAR_EMTA_SEX_NB_A", sex="SEX_T")
    monthly = monthly[monthly["geo_code"].isin(countries)]
    oecd = load_oecd_avg_wage(settings)
    if not oecd.empty:
        oecd = oecd[oecd["geo_code"].isin(countries)]

    rows: list[dict[str, Any]] = []
    compute_time = utc_now_iso()

    # Tier A: real hourly
    if not hourly.empty and not cpi_p.empty:
        m = hourly.merge(cpi_p, on=["geo_code", "year"], how="inner")
        m = m[m["cpi"] > 0]
        for r in m.itertuples(index=False):
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D1",
                    "metric_id": "real_hourly_earnings",
                    "formula_id": "D1-A",
                    "value": float(r.value) / float(r.cpi),
                    "unit": "local_currency_per_hour / CPI_2010=100",
                    "role": "direct",
                    "level": "Basic",
                    "earnings_tier": "hourly",
                    "panel": "",
                    "disclaimer": "",
                    "input_sources": "ilostat|wb_wdi",
                    "input_indicator_codes": "EAR_EHRA_SEX_NB_A|FP.CPI.TOTL",
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS["D1-A"]["expression"],
                    "notes": "sex=SEX_T; CPI base 2010=100 (WDI primary)",
                }
            )

    # Tier B: real monthly
    if not monthly.empty and not cpi_p.empty:
        m = monthly.merge(cpi_p, on=["geo_code", "year"], how="inner")
        m = m[m["cpi"] > 0]
        for r in m.itertuples(index=False):
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D1",
                    "metric_id": "real_monthly_earnings",
                    "formula_id": "D1-B",
                    "value": float(r.value) / float(r.cpi),
                    "unit": "local_currency_per_month / CPI_2010=100",
                    "role": "direct",
                    "level": "Basic",
                    "earnings_tier": "monthly",
                    "panel": "",
                    "disclaimer": "",
                    "input_sources": "ilostat|wb_wdi",
                    "input_indicator_codes": "EAR_EMTA_SEX_NB_A|FP.CPI.TOTL",
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS["D1-B"]["expression"],
                    "notes": "sex=SEX_T; CPI base 2010=100 (WDI primary)",
                }
            )

    # Tier C: OECD (already PPP constant)
    if not oecd.empty:
        for r in oecd.itertuples(index=False):
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D1",
                    "metric_id": "oecd_avg_annual_wage_ppp",
                    "formula_id": "D1-C",
                    "value": float(r.value),
                    "unit": "USD_PPP_constant_annual",
                    "role": "direct",
                    "level": "Basic",
                    "earnings_tier": "oecd_annual",
                    "panel": "",
                    "disclaimer": "",
                    "input_sources": "oecd_de",
                    "input_indicator_codes": "DSD_EARNINGS@AV_AN_WAGE",
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS["D1-C"]["expression"],
                    "notes": "Do not divide by WDI CPI; OECD subset only",
                }
            )

    detail = _metric_rows(rows)

    # Best-available primary pick per country-year
    primary_rows: list[dict[str, Any]] = []
    if not detail.empty:
        tier_rank = {"hourly": 0, "monthly": 1, "oecd_annual": 2}
        d = detail.copy()
        d["_rank"] = d["earnings_tier"].map(tier_rank)
        d = d.sort_values(["geo_code", "year", "_rank"])
        best = d.drop_duplicates(subset=["geo_code", "year"], keep="first")
        for r in best.itertuples(index=False):
            primary_rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D1",
                    "metric_id": "labor_purchasing_power_best",
                    "formula_id": r.formula_id,
                    "value": float(r.value),
                    "unit": r.unit,
                    "role": "direct",
                    "level": "Basic",
                    "earnings_tier": r.earnings_tier,
                    "panel": "",
                    "disclaimer": "",
                    "input_sources": r.input_sources,
                    "input_indicator_codes": r.input_indicator_codes,
                    "download_time": r.download_time,
                    "url": r.url,
                    "definition": f"best-available tier → {r.formula_id}",
                    "notes": f"selected_tier={r.earnings_tier}; underlying={r.metric_id}",
                }
            )
    primary = _metric_rows(primary_rows)
    return pd.concat([detail, primary], ignore_index=True)


def compute_d2(settings: Settings, countries: set[str]) -> pd.DataFrame:
    """NA-account surplus proxy with mandatory disclaimer."""
    con = load_wdi_indicator(settings, "NE.CON.PRVT.PC.KD")
    annty = load_wdi_indicator(settings, "NY.ADJ.NNTY.PC.KD")
    con = con[con["geo_code"].isin(countries)]
    annty = annty[annty["geo_code"].isin(countries)]
    if con.empty or annty.empty:
        return _empty_metric_frame()

    m = series_to_panel(con, "con_pc").merge(
        series_to_panel(annty, "annty_pc"), on=["geo_code", "year"], how="inner"
    )
    m = m[m["annty_pc"] > 0]
    # Keep mathematically defined ratios; extreme values flagged in notes, not filled.
    compute_time = utc_now_iso()
    rows = []
    for r in m.itertuples(index=False):
        val = 1.0 - float(r.con_pc) / float(r.annty_pc)
        note = "proxy=NA_accounts; CON includes NPISH"
        if val < -2 or val > 1:
            note += f"; extreme_ratio_review value={val:.4f}"
        rows.append(
            {
                "geo_code": r.geo_code,
                "year": int(r.year),
                "dimension": "D2",
                "metric_id": "surplus_proxy_na",
                "formula_id": "D2-B",
                "value": val,
                "unit": "ratio",
                "role": "proxy",
                "level": "Basic",
                "earnings_tier": "",
                "panel": "",
                "disclaimer": D2_PROXY_DISCLAIMER,
                "input_sources": "wb_wdi",
                "input_indicator_codes": "NE.CON.PRVT.PC.KD|NY.ADJ.NNTY.PC.KD",
                "download_time": compute_time,
                "url": "https://api.worldbank.org/v2/country/all/indicator/NY.ADJ.NNTY.PC.KD",
                "definition": FORMULA_IDS["D2-B"]["expression"],
                "notes": note,
            }
        )
    return _metric_rows(rows)


def compute_d3(settings: Settings, countries: set[str]) -> pd.DataFrame:
    """Three unfused panels: employment buffer, quality, safety net."""
    compute_time = utc_now_iso()
    rows: list[dict[str, Any]] = []

    # Panel EMP: prefer ILO observed unemployment 15+, else WDI modeled
    ilo_u = load_ilo_indicator(
        settings,
        "UNE_DEAP_SEX_AGE_RT_A",
        sex="SEX_T",
        prefer_classif1=[
            "AGE_YTHADULT_YGE15",
            "AGE_AGGREGATE_YGE15",
            "AGE_YTHADULT_Y15-64",
        ],
    )
    ilo_u = ilo_u[ilo_u["geo_code"].isin(countries)] if not ilo_u.empty else ilo_u
    wdi_u = load_wdi_indicator(settings, "SL.UEM.TOTL.ZS")
    wdi_u = wdi_u[wdi_u["geo_code"].isin(countries)]

    ilo_keys = set(zip(ilo_u["geo_code"], ilo_u["year"])) if not ilo_u.empty else set()
    if not ilo_u.empty:
        for r in ilo_u.itertuples(index=False):
            u = float(r.value)
            if u < 0 or u > 100:
                continue
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D3",
                    "metric_id": "employment_buffer",
                    "formula_id": "D3-EMP",
                    "value": 1.0 - u / 100.0,
                    "unit": "ratio_1_minus_u",
                    "role": "direct",
                    "level": "Basic",
                    "earnings_tier": "",
                    "panel": "employment",
                    "disclaimer": "",
                    "input_sources": "ilostat",
                    "input_indicator_codes": "UNE_DEAP_SEX_AGE_RT_A",
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS["D3-EMP"]["expression"],
                    "notes": f"sex=SEX_T; classif1={getattr(r, 'classif1', '')}; u={u}",
                }
            )
    if not wdi_u.empty:
        for r in wdi_u.itertuples(index=False):
            key = (r.geo_code, int(r.year))
            if key in ilo_keys:
                continue  # prefer ILO when both exist for same country-year
            u = float(r.value)
            if u < 0 or u > 100:
                continue
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D3",
                    "metric_id": "employment_buffer",
                    "formula_id": "D3-EMP",
                    "value": 1.0 - u / 100.0,
                    "unit": "ratio_1_minus_u",
                    "role": "proxy",
                    "level": "Basic",
                    "earnings_tier": "",
                    "panel": "employment",
                    "disclaimer": "WDI modeled ILO estimate — not fused with observed ILO",
                    "input_sources": "wb_wdi",
                    "input_indicator_codes": "SL.UEM.TOTL.ZS",
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS["D3-EMP"]["expression"],
                    "notes": f"modeled_wdi; u={u}",
                }
            )

    # Panel QUAL: vulnerable employment + wage/salaried share (separate metrics)
    for code, metric_id, label in [
        ("SL.EMP.VULN.ZS", "vulnerable_employment_share", "vulnerable"),
        ("SL.EMP.WORK.ZS", "wage_salaried_workers_share", "wage_salaried"),
    ]:
        ser = load_wdi_indicator(settings, code)
        ser = ser[ser["geo_code"].isin(countries)]
        for r in ser.itertuples(index=False):
            v = float(r.value)
            if v < 0 or v > 100:
                continue
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D3",
                    "metric_id": metric_id,
                    "formula_id": "D3-QUAL",
                    "value": v,
                    "unit": "percent",
                    "role": "proxy",
                    "level": "Basic",
                    "earnings_tier": "",
                    "panel": "quality",
                    "disclaimer": "WDI modeled ILO estimate",
                    "input_sources": "wb_wdi",
                    "input_indicator_codes": code,
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS["D3-QUAL"]["expression"],
                    "notes": f"quality_panel={label}; not_fused",
                }
            )

    # Panel NET: social protection coverage
    net = load_ilo_indicator(
        settings,
        "SDG_0131_SEX_SOC_RT_A",
        sex="SEX_T",
        prefer_classif1=["SOC_CONTIG_TOTAL", "SOC_PROTECTION_TOTAL"],
    )
    if not net.empty:
        net = net[net["geo_code"].isin(countries)]
        for r in net.itertuples(index=False):
            v = float(r.value)
            if v < 0 or v > 100:
                continue
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D3",
                    "metric_id": "social_protection_coverage",
                    "formula_id": "D3-NET",
                    "value": v,
                    "unit": "percent",
                    "role": "proxy",
                    "level": "Basic",
                    "earnings_tier": "",
                    "panel": "safety_net",
                    "disclaimer": "",
                    "input_sources": "ilostat",
                    "input_indicator_codes": "SDG_0131_SEX_SOC_RT_A",
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS["D3-NET"]["expression"],
                    "notes": f"classif1={getattr(r, 'classif1', '')}; not_fused; no_DSR",
                }
            )

    return _metric_rows(rows)


def compute_d4(settings: Settings, countries: set[str]) -> pd.DataFrame:
    """Time freedom from paid weekly hours only; H_ref=40."""
    hours = load_ilo_indicator(settings, "HOW_TEMP_SEX_NB_A", sex="SEX_T")
    hours = hours[hours["geo_code"].isin(countries)] if not hours.empty else hours
    if hours.empty:
        return _empty_metric_frame()
    compute_time = utc_now_iso()
    rows = []
    for r in hours.itertuples(index=False):
        h = float(r.value)
        if h <= 0:
            continue
        val = 1.0 - h / H_REF_PAID_HOURS
        note = f"H_avg={h}; H_ref={H_REF_PAID_HOURS:g}; unpaid_care_excluded"
        if h > 80:
            note += "; extreme_hours_review"
        rows.append(
            {
                "geo_code": r.geo_code,
                "year": int(r.year),
                "dimension": "D4",
                "metric_id": "time_freedom",
                "formula_id": "D4-A",
                "value": val,
                "unit": "ratio",
                "role": "direct",
                "level": "Basic",
                "earnings_tier": "",
                "panel": "",
                "disclaimer": "",
                "input_sources": "ilostat",
                "input_indicator_codes": "HOW_TEMP_SEX_NB_A",
                "download_time": getattr(r, "download_time", "") or compute_time,
                "url": getattr(r, "url", ""),
                "definition": FORMULA_IDS["D4-A"]["expression"],
                "notes": note,
            }
        )
    return _metric_rows(rows)


def compute_d5(settings: Settings, countries: set[str]) -> pd.DataFrame:
    """Gini primary; income shares as satellites; missing stays NA (no zero-fill)."""
    compute_time = utc_now_iso()
    rows: list[dict[str, Any]] = []

    gini = load_wdi_indicator(settings, "SI.POV.GINI")
    gini = gini[gini["geo_code"].isin(countries)]
    for r in gini.itertuples(index=False):
        v = float(r.value)
        # WDI Gini is typically 0–100 scale
        if v < 0 or v > 100:
            continue
        rows.append(
            {
                "geo_code": r.geo_code,
                "year": int(r.year),
                "dimension": "D5",
                "metric_id": "gini",
                "formula_id": "D5-B",
                "value": v,
                "unit": "gini_index_0_100",
                "role": "direct",
                "level": "Basic",
                "earnings_tier": "",
                "panel": "primary",
                "disclaimer": "",
                "input_sources": "wb_wdi",
                "input_indicator_codes": "SI.POV.GINI",
                "download_time": getattr(r, "download_time", "") or compute_time,
                "url": getattr(r, "url", ""),
                "definition": FORMULA_IDS["D5-B"]["expression"],
                "notes": "primary_metric; missing_years_not_imputed",
            }
        )

    for code, metric_id, fid in [
        ("SI.DST.FRST.20", "income_share_bottom20", "D5-SAT-BOT20"),
        ("SI.DST.10TH.10", "income_share_top10", "D5-SAT-TOP10"),
    ]:
        ser = load_wdi_indicator(settings, code)
        ser = ser[ser["geo_code"].isin(countries)]
        for r in ser.itertuples(index=False):
            v = float(r.value)
            if v < 0 or v > 100:
                continue
            rows.append(
                {
                    "geo_code": r.geo_code,
                    "year": int(r.year),
                    "dimension": "D5",
                    "metric_id": metric_id,
                    "formula_id": fid,
                    "value": v,
                    "unit": "percent_share",
                    "role": "direct",
                    "level": "Basic",
                    "earnings_tier": "",
                    "panel": "satellite",
                    "disclaimer": "",
                    "input_sources": "wb_wdi",
                    "input_indicator_codes": code,
                    "download_time": getattr(r, "download_time", "") or compute_time,
                    "url": getattr(r, "url", ""),
                    "definition": FORMULA_IDS[fid]["expression"],
                    "notes": "satellite_not_primary",
                }
            )
    return _metric_rows(rows)


def build_country_year_wide(metrics: pd.DataFrame) -> pd.DataFrame:
    """Pivot selected primary metrics to a country-year wide table (NA if missing)."""
    if metrics.empty:
        return pd.DataFrame()

    primary_map = {
        ("D1", "labor_purchasing_power_best"): "d1_best_value",
        ("D2", "surplus_proxy_na"): "d2_surplus_proxy",
        ("D3", "employment_buffer"): "d3_employment_buffer",
        ("D4", "time_freedom"): "d4_time_freedom",
        ("D5", "gini"): "d5_gini",
    }
    pieces = []
    for (dim, mid), col in primary_map.items():
        sub = metrics[(metrics["dimension"] == dim) & (metrics["metric_id"] == mid)][
            ["geo_code", "year", "value", "formula_id", "role", "earnings_tier", "disclaimer"]
        ].copy()
        if sub.empty:
            continue
        sub = sub.rename(
            columns={
                "value": col,
                "formula_id": f"{col}_formula_id",
                "role": f"{col}_role",
                "earnings_tier": f"{col}_earnings_tier",
                "disclaimer": f"{col}_disclaimer",
            }
        )
        # Drop unused tier/disclaimer cols for non-D1/D2
        if col != "d1_best_value":
            sub = sub.drop(columns=[f"{col}_earnings_tier"], errors="ignore")
        if col != "d2_surplus_proxy":
            sub = sub.drop(columns=[f"{col}_disclaimer"], errors="ignore")
        pieces.append(sub)

    if not pieces:
        return pd.DataFrame()

    wide = pieces[0]
    for p in pieces[1:]:
        wide = wide.merge(p, on=["geo_code", "year"], how="outer")

    # Attach D3 quality / net as optional columns (still not fused)
    for mid, col in [
        ("vulnerable_employment_share", "d3_vulnerable_emp_share"),
        ("wage_salaried_workers_share", "d3_wage_salaried_share"),
        ("social_protection_coverage", "d3_social_protection_coverage"),
    ]:
        sub = metrics[(metrics["dimension"] == "D3") & (metrics["metric_id"] == mid)][
            ["geo_code", "year", "value"]
        ].rename(columns={"value": col})
        if not sub.empty:
            wide = wide.merge(sub, on=["geo_code", "year"], how="outer")

    for mid, col in [
        ("income_share_bottom20", "d5_income_share_bottom20"),
        ("income_share_top10", "d5_income_share_top10"),
    ]:
        sub = metrics[(metrics["dimension"] == "D5") & (metrics["metric_id"] == mid)][
            ["geo_code", "year", "value"]
        ].rename(columns={"value": col})
        if not sub.empty:
            wide = wide.merge(sub, on=["geo_code", "year"], how="outer")

    wide = wide.sort_values(["geo_code", "year"]).reset_index(drop=True)
    return wide
