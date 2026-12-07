"""DuckDB + Parquet + CSV output conventions with provenance fields."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import duckdb
import pandas as pd

PROVENANCE_FIELDS = (
    "source",
    "indicator_code",
    "unit",
    "definition",
    "year",
    "download_time",
    "url",
)

STANDARD_VALUE_FIELDS = (
    "geo_code",
    "geo_name",
    "value",
    "freq",
    "obs_status",
    "notes",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class Provenance:
    source: str
    indicator_code: str
    unit: str = ""
    definition: str = ""
    year: int | str | None = None
    download_time: str = field(default_factory=utc_now_iso)
    url: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Observation:
    geo_code: str
    value: Any
    year: int | str | None
    geo_name: str = ""
    unit: str = ""
    definition: str = ""
    freq: str = "A"
    obs_status: str = ""
    notes: str = ""
    indicator_code: str = ""
    source: str = ""
    download_time: str = ""
    url: str = ""


class ObservationWriter:
    """Write standardized observation tables to CSV, Parquet, and DuckDB."""

    def __init__(
        self,
        *,
        parquet_dir: Path,
        duckdb_path: Path,
        staged_dir: Path | None = None,
    ) -> None:
        self.parquet_dir = parquet_dir
        self.parquet_dir.mkdir(parents=True, exist_ok=True)
        self.duckdb_path = duckdb_path
        self.duckdb_path.parent.mkdir(parents=True, exist_ok=True)
        self.staged_dir = staged_dir
        if self.staged_dir:
            self.staged_dir.mkdir(parents=True, exist_ok=True)

    def observations_to_frame(
        self,
        rows: Iterable[Observation | dict[str, Any]],
        provenance: Provenance | None = None,
    ) -> pd.DataFrame:
        records: list[dict[str, Any]] = []
        for row in rows:
            if isinstance(row, Observation):
                record = asdict(row)
            else:
                record = dict(row)
            if provenance:
                base = provenance.as_dict()
                # Row-level year / indicator overrides win.
                for key, value in base.items():
                    record.setdefault(key, value)
                if record.get("year") in (None, ""):
                    record["year"] = provenance.year
            records.append(record)

        if not records:
            columns = list(STANDARD_VALUE_FIELDS) + list(PROVENANCE_FIELDS)
            return pd.DataFrame(columns=columns)

        frame = pd.DataFrame.from_records(records)
        preferred = [
            "source",
            "indicator_code",
            "geo_code",
            "geo_name",
            "year",
            "value",
            "unit",
            "definition",
            "freq",
            "obs_status",
            "notes",
            "download_time",
            "url",
        ]
        ordered = [c for c in preferred if c in frame.columns] + [
            c for c in frame.columns if c not in preferred
        ]
        return frame.loc[:, ordered]

    def write(
        self,
        source_id: str,
        dataset: str,
        rows: Iterable[Observation | dict[str, Any]],
        *,
        provenance: Provenance | None = None,
        also_csv: bool = True,
        register_duckdb: bool = True,
    ) -> dict[str, Path]:
        frame = self.observations_to_frame(rows, provenance=provenance)
        out_dir = self.parquet_dir / source_id
        out_dir.mkdir(parents=True, exist_ok=True)
        parquet_path = out_dir / f"{dataset}.parquet"
        frame.to_parquet(parquet_path, index=False)

        paths: dict[str, Path] = {"parquet": parquet_path}

        if also_csv and self.staged_dir is not None:
            csv_dir = self.staged_dir / source_id
            csv_dir.mkdir(parents=True, exist_ok=True)
            csv_path = csv_dir / f"{dataset}.csv"
            frame.to_csv(csv_path, index=False)
            paths["csv"] = csv_path

        if register_duckdb:
            table = f"{source_id}__{dataset}".replace("-", "_").replace(".", "_")
            con = duckdb.connect(str(self.duckdb_path))
            try:
                con.execute(
                    f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM read_parquet(?)",
                    [str(parquet_path)],
                )
            finally:
                con.close()
            paths["duckdb"] = self.duckdb_path

        return paths
