"""Load P0 parquet/raw series and normalize to country-year panels."""

from __future__ import annotations

import gzip
from pathlib import Path
from typing import Iterable

import pandas as pd

from hefi.config import Settings


def load_geography(settings: Settings) -> pd.DataFrame:
    path = settings.deliverables_dir / "geography.csv"
    geo = pd.read_csv(path)
    geo["is_aggregate"] = geo["income_group"].astype(str).str.strip().eq("Aggregates") | geo[
        "region"
    ].astype(str).str.strip().eq("Aggregates")
    return geo


def non_aggregate_iso3(geo: pd.DataFrame) -> set[str]:
    return set(geo.loc[~geo["is_aggregate"], "iso3"].astype(str))


def priority_ready_countries(settings: Settings) -> pd.DataFrame:
    path = settings.data_dir / "manifests" / "priority_ready_countries.csv"
    return pd.read_csv(path)


def _read_parquet_or_empty(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_parquet(path)


def load_wdi_indicator(settings: Settings, code: str) -> pd.DataFrame:
    """Load one WDI indicator; keep non-null values with provenance."""
    safe = code.replace(".", "_")
    path = settings.parquet_dir / "wb_wdi" / f"{safe}.parquet"
    frame = _read_parquet_or_empty(path)
    if frame.empty:
        return frame
    frame = frame.copy()
    frame["year"] = pd.to_numeric(frame["year"], errors="coerce")
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["year", "value", "geo_code"])
    frame["year"] = frame["year"].astype(int)
    frame["geo_code"] = frame["geo_code"].astype(str)
    frame["indicator_code"] = code
    frame["source"] = "wb_wdi"
    return frame


def _ilo_raw_path(settings: Settings, indicator_id: str) -> Path:
    raw = settings.raw_dir / "ilostat" / f"{indicator_id}.csv.gz"
    if raw.exists():
        return raw
    alt = settings.raw_dir / "ilostat" / f"{indicator_id}.csv"
    return alt


def load_ilo_indicator(
    settings: Settings,
    indicator_id: str,
    *,
    sex: str = "SEX_T",
    classif1: str | None | Iterable[str] = None,
    prefer_classif1: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Load ILO series from raw bulk (preferred) or parquet; filter sex/classif."""
    raw = _ilo_raw_path(settings, indicator_id)
    if raw.exists() and raw.suffix == ".gz" or str(raw).endswith(".csv.gz"):
        with gzip.open(raw, "rt", encoding="utf-8") as fh:
            frame = pd.read_csv(fh, low_memory=False)
    elif raw.exists():
        frame = pd.read_csv(raw, low_memory=False)
    else:
        # Fall back to parquet written with sex/classif columns if present.
        pq = settings.parquet_dir / "ilostat" / f"{indicator_id}.parquet"
        frame = _read_parquet_or_empty(pq)
        if frame.empty:
            return frame
        # Reconstruct sex/classif from notes if needed
        if "sex" not in frame.columns and "notes" in frame.columns:
            frame = frame.copy()
            frame["sex"] = frame["notes"].astype(str).str.extract(r"sex=([^;]+)", expand=False)
            frame["sex"] = frame["sex"].fillna("SEX_T")
            frame["classif1"] = (
                frame["notes"].astype(str).str.extract(r"classif1=([^;]+)", expand=False).fillna("")
            )

    frame = frame.copy()
    if "time" in frame.columns:
        frame["year"] = pd.to_numeric(frame["time"], errors="coerce")
    else:
        frame["year"] = pd.to_numeric(frame.get("year"), errors="coerce")
    if "obs_value" in frame.columns:
        frame["value"] = pd.to_numeric(frame["obs_value"], errors="coerce")
    else:
        frame["value"] = pd.to_numeric(frame.get("value"), errors="coerce")
    if "ref_area" in frame.columns:
        frame["geo_code"] = frame["ref_area"].astype(str)
    else:
        frame["geo_code"] = frame["geo_code"].astype(str)

    if "sex" not in frame.columns:
        frame["sex"] = "SEX_T"
    if "classif1" not in frame.columns:
        frame["classif1"] = ""

    frame = frame.dropna(subset=["year", "value", "geo_code"])
    frame["year"] = frame["year"].astype(int)
    frame = frame[
        (frame["year"] >= settings.year_start) & (frame["year"] <= settings.year_end)
    ]
    if sex:
        frame = frame[frame["sex"].astype(str) == sex]

    if prefer_classif1:
        prefs = list(prefer_classif1)
        picked = []
        for code in prefs:
            sub = frame[frame["classif1"].astype(str) == code]
            if not sub.empty:
                picked.append(sub)
        if picked:
            # Prefer first matching classif per geo-year
            stacked = pd.concat(picked, ignore_index=True)
            stacked["_rank"] = stacked["classif1"].astype(str).map(
                {c: i for i, c in enumerate(prefs)}
            )
            stacked = stacked.sort_values("_rank").drop_duplicates(
                subset=["geo_code", "year"], keep="first"
            )
            frame = stacked.drop(columns=["_rank"], errors="ignore")
        elif classif1 is None:
            # No preferred classif present — keep rows with empty/total-like classif if any
            totals = frame[
                frame["classif1"].astype(str).isin(["", "nan", "Total", "SOC_CONTIG_TOTAL"])
            ]
            frame = totals if not totals.empty else frame
    elif classif1 is not None:
        if isinstance(classif1, str):
            frame = frame[frame["classif1"].astype(str) == classif1]
        else:
            allowed = set(classif1)
            frame = frame[frame["classif1"].astype(str).isin(allowed)]

    # Provenance
    url = f"https://rplumber.ilo.org/data/indicator?id={indicator_id}&format=csv.gz"
    out = pd.DataFrame(
        {
            "source": "ilostat",
            "indicator_code": indicator_id,
            "geo_code": frame["geo_code"].astype(str),
            "year": frame["year"].astype(int),
            "value": frame["value"].astype(float),
            "sex": frame["sex"].astype(str),
            "classif1": frame["classif1"].astype(str),
            "url": url,
            "download_time": "",
            "unit": "",
            "definition": "",
            "freq": "A",
            "obs_status": frame["obs_status"].astype(str)
            if "obs_status" in frame.columns
            else "",
            "notes": "",
        }
    )
    # Attach download_time from parquet if available
    pq = settings.parquet_dir / "ilostat" / f"{indicator_id}.parquet"
    if pq.exists():
        meta = pd.read_parquet(pq, columns=["download_time"] if True else None)
        if "download_time" in meta.columns and len(meta):
            out["download_time"] = str(meta["download_time"].dropna().iloc[0])
            if "url" in meta.columns:
                out["url"] = str(meta["url"].dropna().iloc[0])
    return out.drop_duplicates(subset=["geo_code", "year"], keep="first")


def load_oecd_avg_wage(settings: Settings) -> pd.DataFrame:
    """OECD average annual wages (USD PPP constant) — already real; do not / CPI."""
    odir = settings.parquet_dir / "oecd_de"
    paths = sorted(odir.glob("*AV_AN_WAGE*.parquet")) if odir.exists() else []
    if not paths:
        return pd.DataFrame()
    frames = [pd.read_parquet(p) for p in paths]
    frame = pd.concat(frames, ignore_index=True)
    frame["year"] = pd.to_numeric(frame["year"], errors="coerce")
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["year", "value", "geo_code"])
    frame["year"] = frame["year"].astype(int)
    frame["geo_code"] = frame["geo_code"].astype(str)
    frame["source"] = "oecd_de"
    frame["indicator_code"] = "DSD_EARNINGS@AV_AN_WAGE"
    return frame.drop_duplicates(subset=["geo_code", "year"], keep="first")


def country_year_index(countries: Iterable[str], years: Iterable[int]) -> pd.DataFrame:
    countries = sorted(set(countries))
    years = sorted(set(int(y) for y in years))
    return pd.MultiIndex.from_product(
        [countries, years], names=["geo_code", "year"]
    ).to_frame(index=False)


def series_to_panel(frame: pd.DataFrame, value_name: str) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["geo_code", "year", value_name])
    out = frame[["geo_code", "year", "value"]].copy()
    out = out.rename(columns={"value": value_name})
    return out.drop_duplicates(subset=["geo_code", "year"], keep="first")
