# Basic HEFI dimensional metrics — method note

**Date:** 2026-12-08（Asia/Shanghai）  
**Status:** Implemented for Phase 2 Basic trial. **No website.** Dimensional metrics remain the audited base layer.  
**Decisions:** Locked in project `docs/phase2-decisions.md` (Basic only; D1 best-available tier; D2 NA proxy with disclaimer; D3 three panels; D4 `H_ref=40` paid hours; D5 Gini primary; within-dimension missing → NA; WDI CPI primary).  
**Composite:** Phase 2 default was “no composite”; a separate **experimental** equal-weight trial lives in [`composite-trial-method.md`](composite-trial-method.md) (explicitly not an official ranking).

## Scope

| Do | Do not |
|----|--------|
| Compute D1–D5 country–year metrics with provenance | Build composite index / rankings |
| Flag `direct` vs `proxy`; attach formula IDs | Use GDP as disposable income |
| Keep D3 employment / quality / safety-net panels separate | Fuse D3 into one resilience score |
| Leave missing cells as NA | Zero-fill or invent statistics |

Universe: the Phase 1 **161** Basic-ready ISO3 economies in `data/manifests/priority_ready_countries.csv`.

## Formulas

| ID | Metric | Expression | Role |
|----|--------|------------|------|
| D1-A | Real hourly earnings | `EAR_EHRA / FP.CPI.TOTL` (sex=SEX_T) | direct |
| D1-B | Real monthly earnings | `EAR_EMTA / FP.CPI.TOTL` | direct |
| D1-C | OECD avg annual wage | `DSD_EARNINGS@AV_AN_WAGE` (USD PPP constant; **do not** re-deflate with WDI CPI) | direct |
| D1 best | Labor purchasing power | Per country–year: hourly → monthly → OECD | direct |
| D2-B | Surplus proxy (NA) | `1 − NE.CON.PRVT.PC.KD / NY.ADJ.NNTY.PC.KD` | **proxy** — title must state national-accounts proxy, not household disposable surplus |
| D3-EMP | Employment buffer | `1 − u/100` (ILO `UNE_DEAP` age 15+ preferred; else WDI modeled `SL.UEM.TOTL.ZS`) | direct or proxy |
| D3-QUAL | Quality panel | Vulnerable employment %; wage/salaried % (not fused) | proxy |
| D3-NET | Safety-net panel | ILO SDG 1.3.1 coverage % (not fused; no DSR) | proxy |
| D4-A | Time freedom | `1 − HOW_TEMP / 40` (paid hours only) | direct |
| D5-B | Gini (primary) | `SI.POV.GINI` | direct |
| D5 satellites | Bottom 20% / top 10% shares | `SI.DST.FRST.20` / `SI.DST.10TH.10` | direct |

## How to run

```bash
# If P0 parquet/raw missing for Basic inputs:
PYTHONPATH=src python scripts/run_p0_download.py \
  --candidates config/basic_candidates.csv \
  --oecd-queries config/basic_oecd_queries.yaml

# Compute Basic dimensions (no composite):
PYTHONPATH=src python scripts/run_basic_dimensions.py
# or: python -m hefi compute-basic
```

## Outputs

| Path | Contents |
|------|----------|
| `data/parquet/hefi_basic/dimensional_metrics_long.parquet` | Long metrics + provenance (gitignored) |
| `data/parquet/hefi_basic/country_year_metrics.parquet` | Wide country–year table (gitignored) |
| `data/staged/hefi_basic/*.csv` | CSV mirrors (gitignored) |
| `data/duckdb/hefi.duckdb` | Tables `hefi_basic__*` (gitignored) |
| `data/deliverables/basic_dimensions_coverage.csv` | Coverage by dimension/metric |
| `data/deliverables/basic_dimensions_latest_year.csv` | Latest-year snapshot for 161 countries |
| `data/deliverables/basic_dimensions_validation.json` | Scheme §7 gates (no composite) |
| `data/manifests/basic_dimensions_latest.json` | Run summary |

## Validation

Gates follow scheme §7 excluding composite construction: provenance, role flags, forbidden-variable scan (no GDP-as-Y_d / debt-stock-as-DSR), non-aggregate geography, modeled vs observed flags on D3 employment, coverage vs 161 list, USA/DEU/JPN availability cross-check, value ranges, disclosure fields, **no composite** latch, no all-zero fill pattern.

## Disclosure

Every published D2 figure must keep the disclaimer:

> 国民账户代理，非家庭可支配剩余 / National-accounts proxy, not household disposable surplus

D1 values from different earnings tiers are **not** unit-comparable across tiers; always show `earnings_tier` / `formula_id`.
