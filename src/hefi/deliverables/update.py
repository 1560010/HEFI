"""Helpers to append/update Phase 1 deliverable CSVs."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from hefi.deliverables.schemas import DELIVERABLE_SCHEMAS, ensure_deliverable_skeletons


def _read_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame(columns=columns)
    frame = pd.read_csv(path)
    for col in columns:
        if col not in frame.columns:
            frame[col] = ""
    return frame.reindex(columns=columns)


def _write_csv(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)


def append_download_log(deliverables_dir: Path, rows: Iterable[dict[str, Any]]) -> Path:
    ensure_deliverable_skeletons(deliverables_dir)
    path = deliverables_dir / "download_log.csv"
    cols = DELIVERABLE_SCHEMAS["download_log"]
    frame = _read_csv(path, cols)
    incoming = pd.DataFrame(list(rows))
    for col in cols:
        if col not in incoming.columns:
            incoming[col] = ""
    incoming = incoming.reindex(columns=cols)
    # Drop prior rows with same run_id to allow reruns
    if "run_id" in frame.columns and not frame.empty:
        frame = frame[~frame["run_id"].isin(incoming["run_id"])]
    out = pd.concat([frame, incoming], ignore_index=True)
    _write_csv(path, out)
    return path


def upsert_indicator_dictionary(
    deliverables_dir: Path, rows: Iterable[dict[str, Any]]
) -> Path:
    ensure_deliverable_skeletons(deliverables_dir)
    path = deliverables_dir / "indicator_dictionary.csv"
    cols = DELIVERABLE_SCHEMAS["indicator_dictionary"]
    frame = _read_csv(path, cols).astype(str)
    incoming = pd.DataFrame(list(rows)).reindex(columns=cols).fillna("").astype(str)
    if frame.empty:
        out = incoming
    else:
        keys = ["source_id", "indicator_code"]
        # Concat + drop-duplicates avoids pandas update() dtype upcast failures
        # when existing CSV inferred empty numeric columns.
        out = (
            pd.concat([frame, incoming], ignore_index=True)
            .drop_duplicates(subset=keys, keep="last")
            .reindex(columns=cols)
        )
    _write_csv(path, out)
    return path


def replace_geography(deliverables_dir: Path, rows: Iterable[dict[str, Any]]) -> Path:
    ensure_deliverable_skeletons(deliverables_dir)
    path = deliverables_dir / "geography.csv"
    cols = DELIVERABLE_SCHEMAS["geography"]
    frame = pd.DataFrame(list(rows)).reindex(columns=cols)
    _write_csv(path, frame)
    return path


def replace_coverage(deliverables_dir: Path, rows: Iterable[dict[str, Any]]) -> Path:
    ensure_deliverable_skeletons(deliverables_dir)
    path = deliverables_dir / "data_coverage.csv"
    cols = DELIVERABLE_SCHEMAS["data_coverage"]
    frame = pd.DataFrame(list(rows)).reindex(columns=cols)
    _write_csv(path, frame)
    return path


def append_quality_issues(
    deliverables_dir: Path, rows: Iterable[dict[str, Any]]
) -> Path:
    ensure_deliverable_skeletons(deliverables_dir)
    path = deliverables_dir / "data_quality_issues.csv"
    cols = DELIVERABLE_SCHEMAS["data_quality_issues"]
    frame = _read_csv(path, cols)
    incoming = pd.DataFrame(list(rows)).reindex(columns=cols)
    if "issue_id" in frame.columns and not frame.empty:
        frame = frame[~frame["issue_id"].isin(incoming["issue_id"])]
    out = pd.concat([frame, incoming], ignore_index=True)
    _write_csv(path, out)
    return path


def write_manifest_json(path: Path, payload: dict[str, Any]) -> Path:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
