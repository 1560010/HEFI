# Experimental HEFI equal-weight composite trial — method note

**Status:** EXPERIMENTAL · **not an official ranking** · no website  
**Date:** 2026-12-08（Asia/Shanghai）  
**User override:** Phase 2 had locked “no composite”; user requested an equal-weight **trial** composite once Basic D1–D5 metrics existed. Official weights remain undecided.

## Inputs

Basic country–year primary metrics from `python -m hefi compute-basic`:

| Dim | Column | Direction for freedom | Notes |
|-----|--------|----------------------|-------|
| D1 | `d1_best_value` | higher better | Best-available earnings tier; **tiers not unit-comparable** |
| D2 | `d2_surplus_proxy` | higher better | **Proxy** — national accounts, not household disposable surplus |
| D3 | `d3_employment_buffer` | higher better | Employment panel only (quality/safety-net **not** fused; no DSR) |
| D4 | `d4_time_freedom` | higher better | Paid hours vs `H_ref=40` |
| D5 | `d5_gini` | **lower** better | Negated before standardization |

Provenance columns (`*_formula_id`, `*_role`, D1 `*_earnings_tier`, D2 disclaimer) are carried into composite outputs.

## Normalization

**Primary method: within-year z-score** across the 161 Basic-ready priority countries that have a non-null value for that dimension in that year.

- Sample SD (`ddof=1`); require ≥3 peers in the normalization group; else z = NA.
- **D1 special case:** z-score **within year and within `earnings_tier`** (hourly / monthly / oecd_annual) so raw unit scales are not mixed.
- **D5:** use `−Gini` before z-score so higher z = more shared / lower inequality.
- **Sensitivity columns:** within-year (and D1 within-tier) min–max in `[0,1]` written as `d*_minmax` but **not** used in the headline score.

Missing raw values stay **NA**. There is **no zero-fill** of missing dimensions into the mean.

## Weights & missing-dimension policy

| Variant | Rule | Column |
|---------|------|--------|
| **Preferred / primary** | Require all 5 dimension z-scores; else **NA** | `hefi_all5` |
| **Secondary** | Equal mean of **present** z-scores only (`1/n`); never treat missing as 0; always emit `n_dims_present`, `present_dims`, `missing_dims` | `hefi_available` |

Default weights when all five present: **1/5 each**. Formula ID: `HEFI-EQ-TRIAL-Z`.

## Headline year selection

Among calendar years with `n_all5 > 0`, pick the year that **maximizes** all-5 country count; ties → **later** year. That panel is `composite_trial_headline_year.csv`.

Same-year alignment means recent years (often 2022–2025) have **zero** all-5 scores when D2 and/or D5 are missing for that year — this is expected, not imputed.

## How to run

```bash
# If Basic inputs missing:
PYTHONPATH=src python scripts/run_p0_download.py \
  --candidates config/basic_candidates.csv \
  --oecd-queries config/basic_oecd_queries.yaml
PYTHONPATH=src python -m hefi compute-basic

# Experimental composite trial:
PYTHONPATH=src python -m hefi compute-composite-trial
# or: PYTHONPATH=src python scripts/run_composite_trial.py
```

## Outputs

| Path | Contents |
|------|----------|
| `data/parquet/hefi_composite_trial/*.parquet` | Full country–year + coverage (gitignored) |
| `data/staged/hefi_composite_trial/*.csv` | CSV mirrors (gitignored) |
| `data/deliverables/composite_trial_headline_year.csv` | All-5 panel for headline year |
| `data/deliverables/composite_trial_latest_all5.csv` | Per-country latest year with all-5 |
| `data/deliverables/composite_trial_year_coverage.csv` | Counts by year |
| `data/deliverables/composite_trial_available_n4plus.csv` | Available-dims sensitivity (≥4 dims) |
| `data/deliverables/composite_trial_summary.json` | Run summary + samples |
| `data/manifests/composite_trial_latest.json` | Same summary |

## Disclosure / caveats

1. **Experimental — not an official HEFI ranking or league table.**
2. Every D2 contribution keeps: 国民账户代理，非家庭可支配剩余 / National-accounts proxy, not household disposable surplus.
3. D1 within-tier z-scores make “relative standing among peer tier” comparable; cross-tier absolute wages are not.
4. Equal weights are a **trial default**, not an endorsed preference scheme.
5. Do not interpret `hefi_available` with only 1–2 dims as a country ranking.
