"""Load HEFI configuration from YAML + environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = ROOT / "config" / "default.yaml"


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    return float(raw) if raw is not None else default


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    return int(raw) if raw is not None else default


@dataclass
class Settings:
    """Runtime settings for collectors."""

    root: Path = ROOT
    data_dir: Path = field(default_factory=lambda: ROOT / "data")
    raw_dir: Path = field(default_factory=lambda: ROOT / "data" / "raw")
    cache_dir: Path = field(default_factory=lambda: ROOT / "data" / "cache")
    staged_dir: Path = field(default_factory=lambda: ROOT / "data" / "staged")
    parquet_dir: Path = field(default_factory=lambda: ROOT / "data" / "parquet")
    duckdb_path: Path = field(default_factory=lambda: ROOT / "data" / "duckdb" / "hefi.duckdb")
    deliverables_dir: Path = field(default_factory=lambda: ROOT / "data" / "deliverables")
    checkpoint_dir: Path = field(
        default_factory=lambda: ROOT / "data" / "cache" / "checkpoints"
    )
    year_start: int = 2000
    year_end: int = field(
        default_factory=lambda: datetime.now(timezone.utc).year
    )
    timeout_seconds: float = 60.0
    max_retries: int = 5
    backoff_base_seconds: float = 1.5
    user_agent: str = "HEFI-collector/0.1 (+https://github.com/1560010/HEFI)"
    rate_limits: dict[str, float] = field(default_factory=dict)
    sources: dict[str, Any] = field(default_factory=dict)
    smoke: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.raw_dir,
            self.cache_dir,
            self.staged_dir,
            self.parquet_dir,
            self.duckdb_path.parent,
            self.deliverables_dir,
            self.checkpoint_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def source_raw_dir(self, source_id: str) -> Path:
        path = self.raw_dir / source_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def source_cache_dir(self, source_id: str) -> Path:
        path = self.cache_dir / source_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def source_parquet_dir(self, source_id: str) -> Path:
        path = self.parquet_dir / source_id
        path.mkdir(parents=True, exist_ok=True)
        return path


def load_settings(config_path: Path | str | None = None) -> Settings:
    """Load YAML defaults, then apply environment overrides."""
    load_dotenv(ROOT / ".env", override=False)

    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with path.open(encoding="utf-8") as fh:
        raw: dict[str, Any] = yaml.safe_load(fh) or {}

    paths = raw.get("paths", {})
    years = raw.get("years", {})
    http = raw.get("http", {})
    rate_limits = dict(raw.get("rate_limits", {}))
    sources = dict(raw.get("sources", {}))
    smoke = dict(raw.get("smoke", {}))

    data_root = Path(_env("HEFI_DATA_DIR", str(ROOT / paths.get("data_dir", "data"))))
    if not data_root.is_absolute():
        data_root = ROOT / data_root

    year_end_raw = _env("HEFI_YEAR_END")
    if year_end_raw:
        year_end = int(year_end_raw)
    elif years.get("end") is not None:
        year_end = int(years["end"])
    else:
        year_end = datetime.now(timezone.utc).year

    settings = Settings(
        root=ROOT,
        data_dir=data_root,
        raw_dir=data_root / "raw",
        cache_dir=data_root / "cache",
        staged_dir=data_root / "staged",
        parquet_dir=data_root / "parquet",
        duckdb_path=data_root / "duckdb" / "hefi.duckdb",
        deliverables_dir=data_root / "deliverables",
        checkpoint_dir=data_root / "cache" / "checkpoints",
        year_start=_env_int("HEFI_YEAR_START", int(years.get("start", 2000))),
        year_end=year_end,
        timeout_seconds=_env_float(
            "HEFI_HTTP_TIMEOUT_SECONDS", float(http.get("timeout_seconds", 60))
        ),
        max_retries=_env_int("HEFI_HTTP_MAX_RETRIES", int(http.get("max_retries", 5))),
        backoff_base_seconds=float(http.get("backoff_base_seconds", 1.5)),
        user_agent=_env(
            "HEFI_USER_AGENT",
            str(http.get("user_agent", "HEFI-collector/0.1")),
        )
        or "HEFI-collector/0.1",
        rate_limits={
            **rate_limits,
            "wb_wdi": _env_float("HEFI_WB_RPS", float(rate_limits.get("wb_wdi", 2.0))),
            "ilostat": _env_float("HEFI_ILO_RPS", float(rate_limits.get("ilostat", 1.0))),
            "oecd_de": _env_float(
                "HEFI_OECD_RPS", float(rate_limits.get("oecd_de", 0.015))
            ),
        },
        sources=sources,
        smoke=smoke,
        raw=raw,
    )
    settings.ensure_dirs()
    return settings
