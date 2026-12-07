# HEFI Phase 1 — P0 data collection

Branch: `cursor/hefi-p0-download-5b4c`  
Window: **2000–latest** (collector uses current UTC year as end).  
Auth: **no API keys** for P0.

## What was downloaded

| Source | Method | Series / flows | Non-null obs (parquet) | Status |
|--------|--------|----------------|------------------------|--------|
| World Bank WDI | Selective API `source=2` | 28 HEFI candidates | ~122,797 | all ok |
| ILOSTAT | rplumber bulk `csv.gz` + TOC | 17 annual `*_A` ids | ~1,368,467 | all ok |
| OECD Data Explorer | SDMX REST (cached; ≤60/hour) | 8 prioritized flows | ~122,033 | all ok |

**Total standardized rows:** ~1.61M  
**Download log:** 56 `ok` rows, **0 errors** (`data/deliverables/download_log.csv`)  
**Geography:** 296 WB countries/economies (`data/deliverables/geography.csv`)  
**Indicator dictionary:** 53 entries (`data/deliverables/indicator_dictionary.csv`)  
**Coverage table:** 56 indicator-level rows (`data/deliverables/data_coverage.csv`)

Runner: `PYTHONPATH=src python scripts/run_p0_download.py`  
Manifest: `data/manifests/p0_latest.json`

## OECD flows pulled

1. `DSD_EARNINGS@AV_AN_WAGE` (USD PPP constant, all REF_AREA)
2. `DSD_EARNINGS@GENDER_WAGE_GAP`
3. `DSD_EARNINGS@DEC_I`
4. `DSD_EARNINGS@MIN2AVE`
5. `DSD_EARNINGS@RMW`
6. `DSD_NAAG@DF_NAAG_V` (households chapter)
7. `DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES`
8. `DSD_EGDNA_INC_HHT@DF_INC_HHT`

Query definitions: `config/p0_oecd_queries.yaml`.

## Large-file / git strategy

These paths are **gitignored** (too large for git; regenerate via the runner + cache):

- `data/raw/<source>/` — untouched downloads (ILO `.csv.gz`, OECD CSV, WDI JSON samples)
- `data/cache/<source>/` — content-addressed HTTP cache (critical for OECD 60/hour)
- `data/parquet/<source>/` — standardized Parquet
- `data/staged/<source>/` — CSV extracts for manual checks
- `data/duckdb/hefi.duckdb` — local DuckDB tables

**Committed instead:**

- `data/deliverables/*.csv` — metadata, logs, coverage
- `data/manifests/*.json` — run summaries
- collector code + `scripts/run_p0_download.py`

To rebuild locally after clone:

```bash
pip install -r requirements.txt
PYTHONPATH=src python scripts/run_p0_download.py
```

Checkpoints under `data/cache/checkpoints/` allow resume without re-downloading completed series (OECD responses also hit the file cache).

## Failures / caveats

- No hard download failures in this P0 run.
- ILO SDMX **data** endpoints may 403 — bulk rplumber path used instead.
- OECD is not global coverage (members/partners only).
- WDI poverty/Gini series are survey-sparse by nature (see low `n_obs` vs population).
- `SI.SPR.PCAP.ZG` (shared prosperity growth) has very sparse coverage (~123 obs).
- Full `WDI_CSV.zip` (~282MB) **not** pulled — selective API covered HEFI candidates.
- Quality issues CSV remains empty (header only); sparse series are expected, not treated as fetch failures.

## Out of scope

No website, no HEFI composite index calculation, no imputation / zero-fill / AI-generated values.
