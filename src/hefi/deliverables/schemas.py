"""Placeholder schemas for Phase 1 deliverable tables."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

DELIVERABLE_SCHEMAS: dict[str, list[str]] = {
    "data_sources": [
        "source_id",
        "name",
        "priority",
        "organization",
        "access_type",
        "base_url",
        "docs_url",
        "auth_required",
        "terms_url",
        "update_frequency",
        "geo_coverage_notes",
        "time_coverage_notes",
        "python_approach",
        "status",
        "notes",
    ],
    "indicator_dictionary": [
        "indicator_id",
        "source_id",
        "indicator_code",
        "name",
        "unit",
        "definition",
        "hefi_theme",
        "frequency",
        "geo_level",
        "nominal_or_real",
        "mean_or_median",
        "household_or_individual",
        "pre_or_post_tax",
        "observed_or_estimated",
        "notes",
    ],
    "geography": [
        "geo_code",
        "geo_name",
        "iso2",
        "iso3",
        "region",
        "income_group",
        "source_id",
        "source_geo_code",
        "notes",
    ],
    "data_coverage": [
        "source_id",
        "indicator_code",
        "geo_code",
        "year_min",
        "year_max",
        "n_years",
        "n_obs",
        "missingness_notes",
    ],
    "data_quality_issues": [
        "issue_id",
        "source_id",
        "indicator_code",
        "geo_code",
        "year",
        "severity",
        "description",
        "resolution_status",
        "notes",
    ],
    "download_log": [
        "run_id",
        "source_id",
        "started_at",
        "finished_at",
        "status",
        "bytes_downloaded",
        "n_records",
        "url",
        "cache_hit",
        "error",
        "notes",
    ],
}


def ensure_deliverable_skeletons(directory: Path) -> list[Path]:
    """Create header-only CSV skeletons if missing."""
    directory.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, columns in DELIVERABLE_SCHEMAS.items():
        path = directory / f"{name}.csv"
        if path.exists():
            continue
        pd.DataFrame(columns=columns).to_csv(path, index=False)
        written.append(path)
    return written
