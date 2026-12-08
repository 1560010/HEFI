# HEFI — Household Economic Freedom Index

Phase 1 focus: **public data collection, metadata, and coverage analysis only**.

- No website
- No unverified composite index calculation
- No AI-generated or imputed official statistics
- Free public sources only (no paid commercial APIs)

Repository: https://github.com/1560010/HEFI

## Layout

```text
config/default.yaml          # paths, years 2000–latest, rate limits, smoke codes
src/hefi/
  config.py                  # YAML + env loader
  cli.py                     # `python -m hefi …`
  utils/                     # HTTP, cache, checkpoint, rate limit, DuckDB/Parquet/CSV
  collectors/                # one module per data source
  deliverables/schemas.py    # skeleton tables
data/
  raw/<source>/              # untouched downloads (gitignored)
  cache/<source>/            # content-addressed HTTP cache (gitignored)
  staged/<source>/           # human-check CSV extracts (gitignored)
  parquet/<source>/          # standardized parquet (gitignored)
  duckdb/hefi.duckdb         # local analytics DB (gitignored)
  deliverables/*.csv         # Phase 1 table skeletons / copies
scripts/smoke_download.py
```

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# or: pip install -e .

cp .env.example .env   # optional; P0 needs no secrets
python -m hefi init-deliverables
```

### Environment variables

See [`.env.example`](.env.example). Important knobs:

| Variable | Purpose |
|----------|---------|
| `HEFI_DATA_DIR` | Override data root |
| `HEFI_YEAR_START` / `HEFI_YEAR_END` | Analysis window (default 2000–current UTC year) |
| `HEFI_WB_RPS` / `HEFI_ILO_RPS` / `HEFI_OECD_RPS` | Per-source rate limits |
| `HEFI_HTTP_TIMEOUT_SECONDS` / `HEFI_HTTP_MAX_RETRIES` | HTTP behaviour |

**P0 API keys required: none.** Optional later: `FAOSTAT_BEARER_TOKEN` only if using authenticated FAO services (bulk path avoids this).

## How to run downloads

List collectors:

```bash
python -m hefi list-sources
```

Smoke tests (small live pulls; preferred first step):

```bash
python -m hefi smoke
# or one source:
python -m hefi smoke --source wb_wdi
python -m hefi smoke --source ilostat
python -m hefi smoke --source oecd_de
# wrapper:
python scripts/smoke_download.py --source wb_wdi
```

Selective collect modes:

```bash
python -m hefi collect --source wb_wdi --mode api --indicator FP.CPI.TOTL
python -m hefi collect --source ilostat --mode bulk_selected --indicator EMP_2EMP_SEX_ECO_NB_A
python -m hefi collect --source oecd_de --mode list_dataflows
```

### P0 HEFI-candidate download

Uses survey `indicator_candidates.csv` + `config/p0_oecd_queries.yaml`:

```bash
PYTHONPATH=src python scripts/run_p0_download.py
# or one source:
PYTHONPATH=src python scripts/run_p0_download.py --only wb_wdi
PYTHONPATH=src python scripts/run_p0_download.py --only ilostat
PYTHONPATH=src python scripts/run_p0_download.py --only oecd_de
```

Large raw/cache/parquet/DuckDB files stay gitignored under `data/`. Commit-friendly outputs:

- `data/deliverables/*.csv` (logs, dictionary, geography, coverage)
- `data/manifests/p0_latest.json`

OECD: hard limit **60 data downloads/hour** — responses are cached; prefer the prioritized query list.

## Data sources (P0)

| ID | Source | Access | Notes |
|----|--------|--------|-------|
| `wb_wdi` | World Bank WDI | `api.worldbank.org/v2` + bulk `WDI_CSV.zip` | `source=2`; no key |
| `ilostat` | ILOSTAT | Prefer `rplumber.ilo.org` bulk `csv.gz` + TOC | SDMX **data** may 403 |
| `oecd_de` | OECD Data Explorer | `sdmx.oecd.org/public/rest` | **60 data downloads/hour** — cache heavily |

Survey inventory lives in the project store (`docs/data_sources.csv`). A starter copy can be placed under `data/deliverables/`.

## Output conventions

Standardized observation columns include provenance:

`source`, `indicator_code`, `unit`, `definition`, `year`, `download_time`, `url`

plus `geo_code`, `geo_name`, `value`, `freq`, `obs_status`, `notes`.

Writers emit:

1. Parquet under `data/parquet/<source>/`
2. CSV under `data/staged/<source>/` (manual inspection)
3. DuckDB table `<source>__<dataset>` in `data/duckdb/hefi.duckdb`

Raw bytes stay under `data/raw/<source>/` and are never mixed across sources.

## Deliverable table skeletons

```bash
python -m hefi init-deliverables
```

Creates header-only CSVs when missing:

- `data_sources.csv`
- `indicator_dictionary.csv`
- `geography.csv`
- `data_coverage.csv`
- `data_quality_issues.csv`
- `download_log.csv`

## Quality red lines

Distinguish household totals vs per capita, mean vs median, nominal vs real, pre- vs post-tax, income vs consumption, flow vs stock, survey vs national accounts, observed vs estimated, country vs region. Do not substitute GDP for disposable income, consumption for necessary living costs, or debt stock for debt service. Do not fill missing with zeros or LLM-invented values.

## P0 status

Selective P0 downloads for HEFI candidates are implemented via `scripts/run_p0_download.py`. See [`docs/p0-data-collection.md`](docs/p0-data-collection.md) for coverage, OECD flow list, and the large-file gitignore strategy.

## Availability report (Phase 1 stop)

See [`docs/data_availability_report.md`](docs/data_availability_report.md) for coverage analysis answering the task-book availability questions. Regenerate tables with:

```bash
PYTHONPATH=src python scripts/analyze_p0_coverage.py
```

**Phase 1 stops here** — no website and no HEFI composite index until the next stage is confirmed.

## Phase 2 — Basic dimensional metrics

Locked decisions: Basic D1–D5 first; D2 national-accounts proxy with disclaimer; D4 `H_ref=40` paid hours; D5 Gini primary. Method note: [`docs/basic-dimensions-method.md`](docs/basic-dimensions-method.md).

```bash
# Selective P0 inputs for Basic formulas (if parquet/raw missing):
PYTHONPATH=src python scripts/run_p0_download.py \
  --candidates config/basic_candidates.csv \
  --oecd-queries config/basic_oecd_queries.yaml

# Compute D1–D5 (auditable; dimensional only):
PYTHONPATH=src python scripts/run_basic_dimensions.py
# or: python -m hefi compute-basic
```

Commit-friendly summaries: `data/deliverables/basic_dimensions_coverage.csv`, `basic_dimensions_latest_year.csv`, `basic_dimensions_validation.json`, `data/manifests/basic_dimensions_latest.json`.

### Experimental equal-weight composite trial (not official)

User override (2026-12-08): run an **experimental** equal-weight composite from Basic dims. **Not an official ranking.** Method: [`docs/composite-trial-method.md`](docs/composite-trial-method.md).

```bash
python -m hefi compute-composite-trial
# or: PYTHONPATH=src python scripts/run_composite_trial.py
```

Deliverables: `data/deliverables/composite_trial_*.csv` (incl. `composite_trial_ranking_100.csv` 百分制) + `composite_trial_summary.json`. Full country–year parquet under `data/parquet/hefi_composite_trial/` (gitignored). Display scores use within-year min–max of the equal-weight z-mean onto **0–100** among all-5 countries (order-preserving).

## License / attribution

Respect each source’s terms (World Bank CC BY 4.0 summary, ILO CC BY 4.0 for recent databases, OECD terms, etc.). Keep `url` + `download_time` on every observation for provenance.
