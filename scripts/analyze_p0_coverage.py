#!/usr/bin/env python3
"""Analyze P0 parquet outputs and refresh coverage / quality deliverables."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hefi.config import load_settings

CANDIDATES = Path(
    "/cursor/stores/self/internal/source-survey/indicator_candidates.csv"
)

# HEFI building-block tags for "complete set" analysis (country-level).
# These are pragmatic Phase-1 readiness proxies — not the final index formula.
BLOCKS = {
    "income": {
        # Prefer household / labor income proxies available in P0
        "primary": [
            ("wb_wdi", "NY.ADJ.NNTY.PC.KD"),
            ("oecd_de", "DSD_EARNINGS@AV_AN_WAGE"),
            ("ilostat", "EAR_EMTA_SEX_NB_A"),
            ("ilostat", "EAR_EHRA_SEX_NB_A"),
        ],
        "description": "Income / earnings / adj. national income per capita",
    },
    "consumption": {
        "primary": [
            ("wb_wdi", "NE.CON.PRVT.PC.KD"),
        ],
        "description": "Households & NPISHs final consumption expenditure per capita",
    },
    "assets": {
        "primary": [
            # No true household asset stock in P0; note as gap. Use savings rate only as weak proxy flag separately.
        ],
        "proxy_only": [
            ("wb_wdi", "NY.GNS.ICTR.ZS"),  # gross savings % GDP — NOT household assets
            ("oecd_de", "DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES"),  # prices not stocks
        ],
        "description": "Household assets / wealth stocks (largely unavailable in P0)",
    },
    "liabilities": {
        "primary": [],
        "proxy_only": [
            ("oecd_de", "DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES"),  # not liability
        ],
        "p1_needed": ["bis_stats:WS_DSR", "bis_stats:WS_TC", "wid:shweal/debt series"],
        "description": "Household liabilities / debt service (not in P0 downloads)",
    },
    "working_time": {
        "primary": [
            ("ilostat", "HOW_TEMP_SEX_NB_A"),
            ("ilostat", "HOW_2TOT_SEX_NB_A"),
            ("ilostat", "EMP_TEMP_SEX_HOW_NB_A"),
            ("wb_wdi", "SL.TLF.PART.ZS"),
        ],
        "description": "Hours worked / part-time employment",
    },
}


def load_geo(settings) -> pd.DataFrame:
    geo = pd.read_csv(settings.deliverables_dir / "geography.csv")
    geo["is_aggregate"] = geo["income_group"].astype(str).str.strip().eq("Aggregates") | geo[
        "region"
    ].astype(str).str.strip().eq("Aggregates")
    return geo


def read_all_obs(parquet_dir: Path) -> pd.DataFrame:
    frames = []
    for source_dir in sorted(parquet_dir.iterdir()):
        if not source_dir.is_dir():
            continue
        source_id = source_dir.name
        for path in sorted(source_dir.glob("*.parquet")):
            if path.name.startswith("smoke_"):
                continue
            df = pd.read_parquet(path)
            df["source"] = df.get("source", source_id)
            df["dataset_file"] = path.name
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["year"] = pd.to_numeric(out["year"], errors="coerce")
    out = out.dropna(subset=["year"])
    out["year"] = out["year"].astype(int)
    # Keep HEFI window
    out = out[(out["year"] >= 2000) & (out["year"] <= 2030)]
    out["geo_code"] = out["geo_code"].astype(str)
    out["indicator_code"] = out["indicator_code"].astype(str)
    # Normalize OECD codes that may be stored as dataflow ids
    return out


def country_set(geo: pd.DataFrame) -> set[str]:
    return set(geo.loc[~geo["is_aggregate"], "geo_code"].astype(str))


def per_indicator_coverage(obs: pd.DataFrame, countries: set[str]) -> pd.DataFrame:
    rows = []
    for (source, code), g in obs.groupby(["source", "indicator_code"], dropna=False):
        geos_all = set(g["geo_code"].unique())
        geos_c = sorted(geos_all & countries)
        # For ILO/OECD codes that are not ISO3, count distinct geo_codes as "economies"
        if source == "wb_wdi":
            n_countries = len(geos_c)
            geo_note = "iso3_countries_only"
        else:
            n_countries = len(geos_all)
            geo_note = "source_native_geo_codes"
            geos_c = sorted(geos_all)
        years = g["year"]
        rows.append(
            {
                "source_id": source,
                "indicator_code": code,
                "geo_code": f"n={n_countries}",
                "year_min": int(years.min()),
                "year_max": int(years.max()),
                "n_years": int(years.nunique()),
                "n_obs": int(len(g)),
                "n_economies": n_countries,
                "missingness_notes": geo_note,
                "sample_geos": ",".join(geos_c[:12]),
            }
        )
    return pd.DataFrame(rows).sort_values(["source_id", "indicator_code"])


def latest_pop(obs: pd.DataFrame, countries: set[str]) -> pd.DataFrame:
    pop = obs[(obs["source"] == "wb_wdi") & (obs["indicator_code"] == "SP.POP.TOTL")].copy()
    pop = pop[pop["geo_code"].isin(countries)]
    # latest year per country
    pop = pop.sort_values("year").groupby("geo_code", as_index=False).tail(1)
    pop = pop.rename(columns={"value": "population", "year": "pop_year"})
    return pop[["geo_code", "population", "pop_year", "geo_name"]]


def _code_match_mask(series: pd.Series, source: str, code: str) -> pd.Series:
    """Match indicator codes; ILO bulk stores ids without trailing _A."""
    if source == "ilostat":
        base = code[:-2] if code.endswith("_A") else code
        return series.isin({code, base, f"{base}_A"})
    return series == code


def has_block(obs: pd.DataFrame, countries: set[str], codes: list[tuple[str, str]]) -> set[str]:
    if not codes:
        return set()
    ok = set()
    for source, code in codes:
        sub = obs[
            (obs["source"] == source) & _code_match_mask(obs["indicator_code"], source, code)
        ]
        geos = set(sub["geo_code"])
        ok |= geos & countries
    return ok


def classify_variables(candidates: pd.DataFrame) -> pd.DataFrame:
    """Mark direct / proxy / not_publicly_available_in_p0 based on survey + downloads."""
    # Codes present in P0 parquet
    settings = load_settings()
    obs = read_all_obs(settings.parquet_dir)
    present = set(zip(obs["source"], obs["indicator_code"])) if not obs.empty else set()

    direct_themes = {
        # Labor earnings / hours / CPI / unemployment etc. usable as inputs (with caveats)
        "EAR_EHRA_SEX_NB_A",
        "EAR_EHRM_SEX_NB_A",
        "EAR_EMTA_SEX_NB_A",
        "EAR_EMTM_SEX_NB_A",
        "EAR_INEE_NOC_NB_A",
        "HOW_TEMP_SEX_NB_A",
        "EMP_TEMP_SEX_HOW_NB_A",
        "UNE_DEAP_SEX_AGE_RT_A",
        "FP.CPI.TOTL",
        "FP.CPI.TOTL.ZG",
        "PA.NUS.PPP",
        "NE.CON.PRVT.PC.KD",
        "SI.POV.GINI",
        "SI.DST.FRST.20",
        "SI.DST.10TH.10",
        "SI.DST.05TH.20",
        "DSD_EARNINGS@AV_AN_WAGE",
        "DSD_EARNINGS@GENDER_WAGE_GAP",
        "DSD_EARNINGS@DEC_I",
        "DSD_EGDNA_INC_HHT@DF_INC_HHT",
        "SP.POP.TOTL",
    }
    proxy = {
        "NY.GDP.PCAP.PP.KD",
        "NY.GDP.PCAP.KD.ZG",
        "SL.GDP.PCAP.EM.KD",
        "NY.ADJ.NNTY.PC.KD",
        "NY.ADJ.NNTY.PC.CD",
        "NY.GNS.ICTR.ZS",
        "GC.TAX.TOTL.GD.ZS",
        "SH.XPD.CHEX.PC.CD",
        "SL.UEM.TOTL.ZS",
        "SL.EMP.TOTL.SP.ZS",
        "SL.EMP.VULN.ZS",
        "SL.TLF.CACT.ZS",
        "SL.EMP.WORK.ZS",
        "SL.TLF.PART.ZS",
        "HOW_2TOT_SEX_NB_A",
        "EMP_2WAP_SEX_AGE_RT_A",
        "EMP_2EMP_SEX_ECO_NB_A",
        "SDG_0111_SEX_AGE_RT_A",
        "SDG_0131_SEX_SOC_RT_A",
        "SDG_0851_SEX_OCU_NB_A",
        "SDG_0852_SEX_AGE_RT_A",
        "CPI_XCPI_COI_RT_A",
        "BX.TRF.PWKR.DT.GD.ZS",
        "DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES",
        "DSD_NAAG@DF_NAAG_V",
        "DSD_EARNINGS@MIN2AVE",
        "DSD_EARNINGS@RMW",
        "EAR_XTLP_SEX_RT_A",
        "SI.POV.DDAY",
        "SI.POV.LMIC",
        "SI.POV.UMIC",
        "SI.SPR.PCAP.ZG",
    }

    rows = []
    for _, r in candidates.iterrows():
        code = r["indicator_or_series_code"]
        sid = r["source_id"]
        # OECD present codes are dataflow ids
        if sid == "ilostat":
            base = code[:-2] if code.endswith("_A") else code
            in_p0 = any(s == sid and c in {code, base, f"{base}_A"} for s, c in present)
        else:
            in_p0 = (sid, code) in present or any(
                s == sid and (code == c or code in c or c in code) for s, c in present
            )
        if sid in {"wb_pip", "wid", "eurostat", "bis_stats", "un_sdg", "china_nbs", "faostat"}:
            use = "not_downloaded_in_p0_but_survey_verified"
            if sid in {"wid"} and "wealth" in (r.get("candidate_variable") or ""):
                use = "p1_direct_candidate_not_in_p0"
            if sid == "bis_stats":
                use = "p1_liability_proxy_not_in_p0"
            if sid == "china_nbs":
                use = "p2_fragile_china_only"
        elif code in direct_themes and in_p0:
            use = "direct_input_with_caveats"
        elif code in proxy and in_p0:
            use = "proxy_only"
        elif in_p0:
            use = "available_classify_manually"
        else:
            use = "not_in_p0_outputs"
        if code.startswith("NY.GDP") or code == "SL.GDP.PCAP.EM.KD":
            use = "proxy_only_do_not_treat_as_disposable_income"
        rows.append(
            {
                **r.to_dict(),
                "hefi_use_class": use,
                "in_p0_outputs": bool(in_p0),
            }
        )
    return pd.DataFrame(rows)


def main() -> int:
    settings = load_settings()
    geo = load_geo(settings)
    countries = country_set(geo)
    obs = read_all_obs(settings.parquet_dir)
    assert not obs.empty, "No parquet observations found"

    # Unique economies actually appearing in any non-smoke P0 file
    wb_geos = set(obs.loc[obs["source"] == "wb_wdi", "geo_code"])
    wb_countries = sorted(wb_geos & countries)
    wb_aggs = sorted(wb_geos - countries)
    ilo_geos = sorted(set(obs.loc[obs["source"] == "ilostat", "geo_code"]))
    oecd_geos = sorted(set(obs.loc[obs["source"] == "oecd_de", "geo_code"]))

    cov = per_indicator_coverage(obs, countries)
    # Write deliverable coverage (schema columns + extras in notes)
    deliverable = cov[
        [
            "source_id",
            "indicator_code",
            "geo_code",
            "year_min",
            "year_max",
            "n_years",
            "n_obs",
            "missingness_notes",
        ]
    ].copy()
    deliverable["missingness_notes"] = (
        cov["missingness_notes"]
        + "; n_economies="
        + cov["n_economies"].astype(str)
        + "; sample="
        + cov["sample_geos"].fillna("")
    )
    deliverable.to_csv(settings.deliverables_dir / "data_coverage.csv", index=False)

    pop = latest_pop(obs, countries)
    world_pop = float(pop["population"].sum())

    # Block completeness among WB ISO3 countries
    block_sets: dict[str, set[str]] = {}
    for name, meta in BLOCKS.items():
        primary = meta.get("primary") or []
        block_sets[name] = has_block(obs, countries, primary)

    income_c = block_sets["income"]
    cons_c = block_sets["consumption"]
    time_c = block_sets["working_time"]
    # assets/liabilities primary empty
    assets_c = block_sets["assets"]
    liab_c = block_sets["liabilities"]

    complete_core = income_c & cons_c & time_c  # without assets/liabilities
    complete_full_requested = complete_core & assets_c & liab_c  # likely empty

    # Priority-ready: core blocks + CPI + population + (earnings OR adj NNTY)
    cpi = has_block(obs, countries, [("wb_wdi", "FP.CPI.TOTL")])
    priority = complete_core & cpi & set(pop["geo_code"])

    def pop_share(geos: set[str]) -> dict[str, Any]:
        sub = pop[pop["geo_code"].isin(geos)]
        p = float(sub["population"].sum()) if len(sub) else 0.0
        return {
            "n_countries": len(geos),
            "population_sum_latest": p,
            "share_of_wb_country_pop": (p / world_pop) if world_pop else None,
            "pop_year_mode": int(sub["pop_year"].mode().iloc[0]) if len(sub) else None,
        }

    # Quality issues from real patterns
    issues = []

    # 1) GDP vs disposable income risk
    issues.append(
        {
            "issue_id": "q-gdp-not-disposable",
            "source_id": "wb_wdi",
            "indicator_code": "NY.GDP.PCAP.PP.KD",
            "geo_code": "",
            "year": "",
            "severity": "high",
            "description": "GDP per capita PPP must not be used as household disposable income for HEFI.",
            "resolution_status": "documented",
            "notes": "Quality red line from project context",
        }
    )
    # 2) Modeled ILO estimates via WDI
    issues.append(
        {
            "issue_id": "q-wdi-ilo-modeled",
            "source_id": "wb_wdi",
            "indicator_code": "SL.UEM.TOTL.ZS",
            "geo_code": "",
            "year": "",
            "severity": "medium",
            "description": "Several WDI labour series are modeled ILO estimates, not direct national observations.",
            "resolution_status": "documented",
            "notes": "Prefer ILOSTAT observed series when both exist; flag estimated vs observed",
        }
    )
    # 3) CPI base year conflict WB vs ILO
    issues.append(
        {
            "issue_id": "q-cpi-base-conflict",
            "source_id": "wb_wdi|ilostat",
            "indicator_code": "FP.CPI.TOTL vs CPI_XCPI_COI_RT_A",
            "geo_code": "",
            "year": "",
            "severity": "high",
            "description": "WB CPI base 2010=100 vs ILO CPI base 2017=100 (COICOP). Not interchangeable without rebasing.",
            "resolution_status": "documented",
            "notes": "Cross-source definition conflict",
        }
    )
    # 4) Consumption includes NPISH
    issues.append(
        {
            "issue_id": "q-consumption-npish",
            "source_id": "wb_wdi",
            "indicator_code": "NE.CON.PRVT.PC.KD",
            "geo_code": "",
            "year": "",
            "severity": "medium",
            "description": "Series is Households AND NPISHs final consumption per capita — not pure household consumption.",
            "resolution_status": "documented",
            "notes": "Do not treat as necessary living cost",
        }
    )
    # 5) No household asset/liability stocks in P0
    issues.append(
        {
            "issue_id": "q-no-hh-balance-sheet",
            "source_id": "p0",
            "indicator_code": "",
            "geo_code": "",
            "year": "",
            "severity": "high",
            "description": "P0 downloads lack household asset stocks and liability/debt-service series required for full HEFI resilience/surplus modules.",
            "resolution_status": "open",
            "notes": "Need P1 WID wealth, BIS DSR/credit; do not use house prices or savings%GDP as assets/liabilities",
        }
    )
    # 6) Sparse shared prosperity
    spr = cov[(cov["source_id"] == "wb_wdi") & (cov["indicator_code"] == "SI.SPR.PCAP.ZG")]
    if len(spr):
        issues.append(
            {
                "issue_id": "q-sparse-shared-prosperity",
                "source_id": "wb_wdi",
                "indicator_code": "SI.SPR.PCAP.ZG",
                "geo_code": "",
                "year": "",
                "severity": "medium",
                "description": f"Shared prosperity growth series very sparse: n_obs={int(spr.iloc[0]['n_obs'])}, economies≈{int(spr.iloc[0]['n_economies'])}.",
                "resolution_status": "documented",
                "notes": "Expected survey sparsity; not a download failure",
            }
        )
    # 7) OECD limited geography
    issues.append(
        {
            "issue_id": "q-oecd-not-global",
            "source_id": "oecd_de",
            "indicator_code": "DSD_EARNINGS@AV_AN_WAGE",
            "geo_code": "",
            "year": "",
            "severity": "medium",
            "description": f"OECD earnings/household flows cover members/partners only (n_geo_codes_in_P0_oecd≈{len(oecd_geos)}), not global.",
            "resolution_status": "documented",
            "notes": "Use for high-income enrichment; not global HEFI backbone",
        }
    )
    # 8) Unemployment WDI vs ILOSTAT dual
    issues.append(
        {
            "issue_id": "q-unemp-dual-source",
            "source_id": "wb_wdi|ilostat",
            "indicator_code": "SL.UEM.TOTL.ZS vs UNE_DEAP_SEX_AGE_RT_A",
            "geo_code": "",
            "year": "",
            "severity": "medium",
            "description": "Overlapping unemployment concepts from WDI (modeled) and ILOSTAT (by sex/age). Values/definitions may diverge.",
            "resolution_status": "documented",
            "notes": "Pick one primary series per country-year with provenance",
        }
    )

    pd.DataFrame(issues).to_csv(
        settings.deliverables_dir / "data_quality_issues.csv", index=False
    )

    candidates = pd.read_csv(CANDIDATES)
    classed = classify_variables(candidates)
    classed.to_csv(
        settings.data_dir / "manifests" / "hefi_variable_classification.csv", index=False
    )

    # Priority country table with population
    priority_df = (
        pop[pop["geo_code"].isin(priority)]
        .merge(geo[["geo_code", "geo_name", "region", "income_group"]], on="geo_code", how="left", suffixes=("", "_g"))
        .sort_values("population", ascending=False)
    )
    priority_df.to_csv(
        settings.data_dir / "manifests" / "priority_ready_countries.csv", index=False
    )

    analysis = {
        "year_window": "2000–latest in files",
        "wb_geography_catalog": {
            "total_rows": int(len(geo)),
            "countries_economies_non_aggregate": int((~geo["is_aggregate"]).sum()),
            "aggregates": int(geo["is_aggregate"].sum()),
        },
        "economies_obtained": {
            "wb_wdi_iso3_countries_with_any_obs": len(wb_countries),
            "wb_wdi_aggregate_codes_with_any_obs": len(wb_aggs),
            "ilostat_distinct_ref_areas": len(ilo_geos),
            "oecd_distinct_ref_areas": len(oecd_geos),
        },
        "population_method": {
            "series": "wb_wdi:SP.POP.TOTL",
            "rule": "For each non-aggregate WB country, take the latest available year in 2000–present; sum populations. Shares use this denominator.",
            "n_countries_with_pop": int(len(pop)),
            "world_pop_sum_latest": world_pop,
            "note": "This is NOT UN world total if some countries lack SP.POP.TOTL; it is the sum over countries present in the WDI pull.",
        },
        "blocks": {
            name: {
                "description": BLOCKS[name]["description"],
                "primary_codes": BLOCKS[name].get("primary"),
                "n_countries": len(block_sets[name]),
                "population": pop_share(block_sets[name]),
            }
            for name in BLOCKS
        },
        "complete_income_consumption_working_time": {
            "definition": "Intersection of countries with ≥1 primary income series AND consumption NE.CON.PRVT.PC.KD AND ≥1 working-time series (ISO3 ∩ WB countries).",
            "n_countries": len(complete_core),
            "population": pop_share(complete_core),
            "assets_and_liabilities_primary_in_p0": False,
            "complete_including_assets_liabilities_n": len(complete_full_requested),
        },
        "priority_ready_for_basic_hefi": {
            "definition": "complete_core ∩ FP.CPI.TOTL ∩ SP.POP.TOTL (ISO3 countries). Still missing household assets/liabilities for FULL HEFI.",
            "n_countries": len(priority),
            "population": pop_share(priority),
            "top15_by_population": priority_df.head(15)[
                ["geo_code", "geo_name", "population", "pop_year", "region", "income_group"]
            ].to_dict(orient="records"),
        },
        "coverage_estimates": {
            "basic_hefi_population_share": pop_share(priority),
            "full_hefi_population_share": {
                "n_countries": 0,
                "population_sum_latest": 0,
                "share_of_wb_country_pop": 0.0,
                "reason": "No P0 primary household asset stock + liability/debt-service coverage; full HEFI not population-ready from P0 alone.",
            },
        },
        "per_indicator": cov.to_dict(orient="records"),
        "variable_class_counts": classed["hefi_use_class"].value_counts().to_dict(),
    }

    out = settings.data_dir / "manifests" / "availability_analysis.json"
    out.write_text(json.dumps(analysis, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: analysis[k] for k in analysis if k != "per_indicator"}, indent=2, default=str))
    print("wrote", out)
    print("coverage rows", len(deliverable))
    print("issues", len(issues))
    print("priority countries", len(priority))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
