"""Offline unit checks for scaffold (no network)."""

from __future__ import annotations

from pathlib import Path

from hefi.config import load_settings
from hefi.deliverables.schemas import DELIVERABLE_SCHEMAS, ensure_deliverable_skeletons
from hefi.utils.checkpoint import CheckpointStore
from hefi.utils.output import Observation, ObservationWriter, Provenance


def test_load_settings_year_window():
    settings = load_settings()
    assert settings.year_start == 2000
    assert settings.year_end >= 2000
    assert "wb_wdi" in settings.sources
    assert settings.sources["oecd_de"]["max_downloads_per_hour"] == 60


def test_deliverable_skeletons(tmp_path: Path):
    written = ensure_deliverable_skeletons(tmp_path)
    assert len(written) == len(DELIVERABLE_SCHEMAS)
    for name, cols in DELIVERABLE_SCHEMAS.items():
        text = (tmp_path / f"{name}.csv").read_text(encoding="utf-8").strip()
        assert text.split(",") == cols


def test_checkpoint_resume(tmp_path: Path):
    store = CheckpointStore(tmp_path, "demo")
    assert store.pending(["a", "b"]) == ["a", "b"]
    store.mark_done("a")
    assert store.pending(["a", "b"]) == ["b"]


def test_observation_writer_parquet_csv_duckdb(tmp_path: Path):
    writer = ObservationWriter(
        parquet_dir=tmp_path / "parquet",
        duckdb_path=tmp_path / "t.duckdb",
        staged_dir=tmp_path / "staged",
    )
    rows = [
        Observation(
            source="wb_wdi",
            indicator_code="FP.CPI.TOTL",
            geo_code="USA",
            geo_name="United States",
            year=2020,
            value=100.0,
            unit="index",
            definition="CPI",
            download_time="2026-12-07T00:00:00+00:00",
            url="https://example.test",
        )
    ]
    paths = writer.write(
        "wb_wdi",
        "demo",
        rows,
        provenance=Provenance(
            source="wb_wdi",
            indicator_code="FP.CPI.TOTL",
            url="https://example.test",
        ),
    )
    assert paths["parquet"].exists()
    assert paths["csv"].exists()
    assert paths["duckdb"].exists()
