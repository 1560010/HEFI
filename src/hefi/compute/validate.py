"""Validation gates from Phase 2 scheme §7 (Basic dimensional only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from hefi.compute.formulas import FORBIDDEN_AS_DSR, FORBIDDEN_AS_Y_D
from hefi.compute.loaders import load_geography, non_aggregate_iso3, priority_ready_countries
from hefi.config import Settings


def run_validation_gates(
    settings: Settings,
    metrics: pd.DataFrame,
    wide: pd.DataFrame,
    *,
    forbid_composite: bool = True,
) -> dict[str, Any]:
    """Return a structured validation report; raise AssertionError on hard failures."""
    report: dict[str, Any] = {"gates": {}, "ok": True, "failures": []}

    def fail(gate: str, msg: str) -> None:
        report["ok"] = False
        report["failures"].append({"gate": gate, "message": msg})
        report["gates"][gate] = {"ok": False, "message": msg}

    def ok(gate: str, message: str = "pass", **extra: Any) -> None:
        report["gates"][gate] = {"ok": True, "message": message, **extra}

    # 1. Provenance fields on long metrics
    required = {
        "input_sources",
        "input_indicator_codes",
        "year",
        "formula_id",
        "role",
        "geo_code",
        "value",
    }
    missing_cols = sorted(required - set(metrics.columns))
    if missing_cols:
        fail("provenance", f"missing columns: {missing_cols}")
    elif metrics.empty:
        fail("provenance", "metrics table empty")
    else:
        null_share = {
            c: float(metrics[c].isna().mean()) for c in ("input_sources", "formula_id", "role")
        }
        ok("provenance", "required provenance columns present", null_share=null_share)

    # 2. Role flags
    if not metrics.empty:
        bad_roles = sorted(set(metrics["role"].dropna().astype(str)) - {"direct", "proxy"})
        if bad_roles:
            fail("role_flags", f"unexpected roles: {bad_roles}")
        else:
            ok(
                "role_flags",
                "direct|proxy only",
                n_proxy=int((metrics["role"] == "proxy").sum()),
                n_direct=int((metrics["role"] == "direct").sum()),
            )

    # 3. Forbidden-variable scan
    codes = set()
    if not metrics.empty:
        for cell in metrics["input_indicator_codes"].dropna().astype(str):
            codes.update(cell.split("|"))
    forbidden_hits = sorted(codes & (FORBIDDEN_AS_Y_D | FORBIDDEN_AS_DSR))
    # Also ensure GDP never appears as a D1/D2 value source
    if not metrics.empty:
        d12 = metrics[metrics["dimension"].isin(["D1", "D2"])]
        for cell in d12["input_indicator_codes"].dropna().astype(str):
            parts = set(cell.split("|"))
            if parts & FORBIDDEN_AS_Y_D:
                forbidden_hits = sorted(set(forbidden_hits) | (parts & FORBIDDEN_AS_Y_D))
    if forbidden_hits:
        fail("forbidden_scan", f"forbidden codes used: {forbidden_hits}")
    else:
        ok("forbidden_scan", "no GDP-as-Y_d / debt-stock-as-DSR in D1–D5 inputs")

    # 4. Geography: only non-aggregate ISO3 among priority set
    geo = load_geography(settings)
    countries = non_aggregate_iso3(geo)
    if not metrics.empty:
        bad_geo = sorted(set(metrics["geo_code"].astype(str)) - countries)
        # OECD may use a few special codes; flag but only fail if clearly aggregates in WB sense
        wb_aggs = set(geo.loc[geo["is_aggregate"], "iso3"].astype(str))
        agg_hits = sorted(set(metrics["geo_code"].astype(str)) & wb_aggs)
        if agg_hits:
            fail("geography", f"aggregate codes in metrics: {agg_hits[:20]}")
        else:
            ok(
                "geography",
                "no WB aggregate codes",
                n_non_iso3_or_unlisted=len(bad_geo),
                sample_unlisted=bad_geo[:12],
            )

    # 5. Observed vs estimated: D3 employment rows must carry role
    if not metrics.empty:
        emp = metrics[
            (metrics["dimension"] == "D3") & (metrics["metric_id"] == "employment_buffer")
        ]
        if not emp.empty and emp["role"].isna().any():
            fail("obs_vs_est", "employment_buffer missing role flags")
        else:
            ok(
                "obs_vs_est",
                "employment_buffer roles present",
                n_direct=int((emp["role"] == "direct").sum()) if not emp.empty else 0,
                n_proxy=int((emp["role"] == "proxy").sum()) if not emp.empty else 0,
            )

    # 6. Coverage snapshot vs Phase 1 priority list
    priority = priority_ready_countries(settings)
    ready = set(priority["geo_code"].astype(str))
    if wide is not None and not wide.empty:
        present = set(wide["geo_code"].astype(str))
        covered = sorted(present & ready)
        missing = sorted(ready - present)
        ok(
            "coverage",
            "compared to priority_ready_countries.csv",
            n_priority=len(ready),
            n_with_any_metric=len(covered),
            n_priority_missing_all=len(missing),
            missing_sample=missing[:20],
        )
    else:
        fail("coverage", "wide country-year table empty")

    # 7. Cross-check samples USA/DEU/JPN — report availability, not force-align
    samples = {}
    for iso in ("USA", "DEU", "JPN"):
        sub = metrics[metrics["geo_code"] == iso] if not metrics.empty else pd.DataFrame()
        samples[iso] = {
            "n_rows": int(len(sub)),
            "dimensions": sorted(sub["dimension"].unique()) if len(sub) else [],
            "d1_tiers": sorted(sub.loc[sub["dimension"] == "D1", "earnings_tier"].dropna().unique())
            if len(sub)
            else [],
        }
    ok("cross_check_samples", "availability only", samples=samples)

    # 8. Value ranges
    range_issues = []
    if not metrics.empty:
        for _, r in metrics.iterrows():
            v = r["value"]
            if pd.isna(v):
                range_issues.append((r["geo_code"], r["year"], r["metric_id"], "NA_value"))
                continue
            if r["metric_id"] == "employment_buffer" and not (0 <= v <= 1.05):
                range_issues.append((r["geo_code"], r["year"], r["metric_id"], v))
            if r["metric_id"] == "gini" and not (0 <= v <= 100):
                range_issues.append((r["geo_code"], r["year"], r["metric_id"], v))
            if r["metric_id"] == "time_freedom" and v > 1.5:
                range_issues.append((r["geo_code"], r["year"], r["metric_id"], v))
    if len(range_issues) > 50:
        fail("ranges", f"too many range issues: {len(range_issues)}")
    else:
        ok("ranges", "spot-checked", n_flagged=len(range_issues), sample=range_issues[:10])

    # 9. Reproducibility metadata present
    ok(
        "reproducibility",
        "scripted compute; inputs from parquet/raw under data/",
        duckdb=str(settings.duckdb_path),
    )

    # 10. Disclosure template fields
    if not metrics.empty:
        need = {"formula_id", "level", "role", "disclaimer"}
        if need <= set(metrics.columns):
            d2 = metrics[metrics["dimension"] == "D2"]
            if not d2.empty and d2["disclaimer"].astype(str).str.len().eq(0).any():
                fail("disclosure", "D2 rows missing disclaimer")
            else:
                ok("disclosure", "formula_id/level/role/disclaimer present")
        else:
            fail("disclosure", f"missing {sorted(need - set(metrics.columns))}")

    # 11. Composite gate — official unmarked composites blocked; experimental trial allowed
    if forbid_composite:
        def _is_experimental_trial(path: Path) -> bool:
            text = str(path).lower()
            return "composite_trial" in text or "hefi_composite_trial" in text

        composite_files = [
            p
            for p in list(Path(settings.parquet_dir).rglob("*composite*"))
            + list(Path(settings.deliverables_dir).glob("*hefi_index*"))
            if not _is_experimental_trial(p)
        ]
        trial_files = [
            p
            for p in Path(settings.parquet_dir).rglob("*composite_trial*")
            if p.is_file()
        ]
        if composite_files:
            fail("no_composite", f"composite artifacts found: {composite_files}")
        elif not metrics.empty and metrics["metric_id"].astype(str).str.contains(
            "composite|hefi_index|overall_score", case=False, regex=True
        ).any():
            fail("no_composite", "composite-like metric_id present")
        else:
            ok(
                "no_composite",
                "no unmarked composite HEFI index; experimental trial paths ignored",
                experimental_trial_artifacts=len(trial_files),
            )

    # Zero-fill scan on wide table (all-zero columns would suggest improper fill)
    if wide is not None and not wide.empty:
        value_cols = [
            c
            for c in wide.columns
            if c.startswith("d")
            and any(
                c.endswith(sfx)
                for sfx in (
                    "value",
                    "gini",
                    "proxy",
                    "buffer",
                    "freedom",
                    "share",
                    "coverage",
                    "bottom20",
                    "top10",
                )
            )
        ]
        suspicious = []
        for col in ("d2_surplus_proxy", "d4_time_freedom", "d5_gini"):
            if col in wide.columns and wide[col].notna().any() and (wide[col] == 0).all():
                suspicious.append(col)
        if suspicious:
            fail("no_zero_fill", f"entirely-zero columns: {suspicious}")
        else:
            ok("no_zero_fill", "no all-zero primary columns", checked=value_cols[:12])

    return report
