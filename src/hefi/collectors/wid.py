"""World Inequality Database (P1).

Prefer HTTP bulk (`data.wid.world`); HTTPS SSL may fail in some environments.
Ingest wealth + after-tax / pre-tax income series needed for Full HEFI (D2/D3/D5).
"""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path
from typing import Any, Iterable

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.geo import iso2_to_iso3
from hefi.utils.output import Observation, Provenance, utc_now_iso

# Concept prefixes from Phase 2 scheme §5.2 / indicator_candidates.
DEFAULT_CONCEPT_PREFIXES: tuple[str, ...] = (
    "adiinc",  # average post-tax disposable income
    "sdiinc",  # share post-tax disposable income
    "aptinc",  # average pre-tax national income
    "sptinc",  # share pre-tax national income
    "shweal",  # net personal wealth share
    "ahweal",  # average net personal wealth
)

# Adults, equal-split (WID coding 992j) — preferred Full HEFI unit.
DEFAULT_AGE_POP_SUFFIX = "992j"

# Key group percentiles for shares / averages (keep compact but useful).
DEFAULT_PERCENTILES: frozenset[str] = frozenset(
    {
        "p0p100",
        "p0p50",
        "p50p90",
        "p90p100",
        "p99p100",
        "p99.9p100",
        "p0p10",
        "p0p20",
        "p80p100",
        "p90p99",
    }
)


@register
class WIDCollector(BaseCollector):
    source_id = "wid"
    priority = "P1"

    @property
    def bulk_base_url(self) -> str:
        return str(
            self.source_cfg.get("bulk_base_url", "http://data.wid.world/bulk_download")
        ).rstrip("/")

    @property
    def all_data_url(self) -> str:
        return str(
            self.source_cfg.get(
                "all_data_url", f"{self.bulk_base_url}/wid_all_data.zip"
            )
        )

    def _geo_csv(self) -> Path:
        return self.settings.deliverables_dir / "geography.csv"

    def fetch_countries_csv(self) -> Path:
        url = f"{self.bulk_base_url}/WID_countries.csv"
        text = self.http.get_text(url, cache_key="WID_countries", cache_suffix=".csv")
        path = self.raw_dir / "WID_countries.csv"
        path.write_text(text, encoding="utf-8")
        return path

    def download_all_data_zip(self, *, use_cache: bool = True) -> tuple[Path, bool]:
        dest = self.raw_dir / "wid_all_data.zip"
        # Large transfer — extend timeout for this client call via stream.
        return self.http.download_to_path(
            self.all_data_url,
            dest,
            cache_key="wid_all_data",
            cache_suffix=".zip",
            use_cache=use_cache,
        )

    def _match_variable(self, variable: str, prefixes: Iterable[str], suffix: str) -> bool:
        if not variable or not variable.endswith(suffix):
            return False
        return any(variable.startswith(p) for p in prefixes)

    def filter_data_rows(
        self,
        rows: Iterable[dict[str, str]],
        *,
        prefixes: Iterable[str],
        suffix: str,
        percentiles: frozenset[str] | None,
        year_start: int,
        year_end: int,
        download_time: str,
        url: str,
        geo_name_by_alpha2: dict[str, str],
    ) -> list[Observation]:
        geo_csv = self._geo_csv()
        out: list[Observation] = []
        for row in rows:
            variable = (row.get("variable") or "").strip()
            if not self._match_variable(variable, prefixes, suffix):
                continue
            percentile = (row.get("percentile") or "").strip()
            if percentiles is not None and percentile not in percentiles:
                continue
            try:
                year = int(float(row.get("year") or ""))
            except (TypeError, ValueError):
                continue
            if year < year_start or year > year_end:
                continue
            raw_val = row.get("value")
            if raw_val is None or raw_val == "":
                continue
            try:
                value = float(raw_val)
            except (TypeError, ValueError):
                continue
            alpha2 = (row.get("country") or "").strip().upper()
            iso3 = iso2_to_iso3(alpha2, geo_csv) or alpha2
            indicator = f"{variable}:{percentile}"
            quality = (row.get("data_quality") or "").strip()
            notes_parts = [
                f"wid_alpha2={alpha2}",
                f"age={row.get('age') or ''}",
                f"pop={row.get('pop') or ''}",
                f"percentile={percentile}",
            ]
            if quality:
                notes_parts.append(f"data_quality={quality}")
            out.append(
                Observation(
                    source=self.source_id,
                    indicator_code=indicator,
                    geo_code=iso3,
                    geo_name=geo_name_by_alpha2.get(alpha2, ""),
                    year=year,
                    value=value,
                    unit="",
                    definition=(
                        f"WID {variable} percentile {percentile} "
                        f"(age={row.get('age')}, pop={row.get('pop')})"
                    ),
                    freq="A",
                    obs_status=quality,
                    notes=";".join(notes_parts),
                    download_time=download_time,
                    url=url,
                )
            )
        return out

    def _read_countries_map(self, path: Path) -> dict[str, str]:
        mapping: dict[str, str] = {}
        with path.open(encoding="utf-8") as fh:
            reader = csv.DictReader(fh, delimiter=";")
            for row in reader:
                alpha2 = (row.get("alpha2") or "").strip().upper()
                name = (row.get("shortname") or row.get("titlename") or "").strip()
                if alpha2:
                    mapping[alpha2] = name
        return mapping

    def ingest_zip(
        self,
        zip_path: Path,
        *,
        prefixes: Iterable[str] | None = None,
        suffix: str | None = None,
        percentiles: frozenset[str] | None = None,
        countries_filter: set[str] | None = None,
    ) -> tuple[list[Observation], dict[str, Any]]:
        prefixes = tuple(prefixes or DEFAULT_CONCEPT_PREFIXES)
        suffix = suffix or DEFAULT_AGE_POP_SUFFIX
        # None percentiles → keep DEFAULT set; empty frozenset means keep all.
        if percentiles is None:
            percentiles = DEFAULT_PERCENTILES
        countries_path = self.raw_dir / "WID_countries.csv"
        if not countries_path.exists():
            self.fetch_countries_csv()
        geo_names = self._read_countries_map(countries_path)
        download_time = utc_now_iso()
        url = self.all_data_url
        year_start = self.settings.year_start
        year_end = self.settings.year_end

        all_obs: list[Observation] = []
        members_seen = 0
        members_used = 0
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                base = Path(name).name
                if not (base.startswith("WID_data_") and base.endswith(".csv")):
                    continue
                members_seen += 1
                alpha2 = base[len("WID_data_") : -len(".csv")].upper()
                if countries_filter and alpha2 not in countries_filter:
                    continue
                members_used += 1
                with zf.open(name) as raw:
                    text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
                    reader = csv.DictReader(text, delimiter=";")
                    obs = self.filter_data_rows(
                        reader,
                        prefixes=prefixes,
                        suffix=suffix,
                        percentiles=percentiles,
                        year_start=year_start,
                        year_end=year_end,
                        download_time=download_time,
                        url=url,
                        geo_name_by_alpha2=geo_names,
                    )
                all_obs.extend(obs)
                self.logger.info(
                    "WID filtered %s -> %s obs (running total %s)",
                    base,
                    len(obs),
                    len(all_obs),
                )
        stats = {
            "zip_members_data": members_seen,
            "members_used": members_used,
            "observations": len(all_obs),
            "prefixes": list(prefixes),
            "suffix": suffix,
            "percentiles": sorted(percentiles) if percentiles else "ALL",
        }
        return all_obs, stats

    def ingest_country_file(
        self,
        alpha2: str,
        *,
        prefixes: Iterable[str] | None = None,
        suffix: str | None = None,
        percentiles: frozenset[str] | None = None,
    ) -> tuple[list[Observation], Path]:
        code = alpha2.upper()
        url = f"{self.bulk_base_url}/WID_data_{code}.csv"
        dest = self.raw_dir / f"WID_data_{code}.csv"
        self.http.download_to_path(
            url,
            dest,
            cache_key=f"WID_data_{code}",
            cache_suffix=".csv",
        )
        countries_path = self.raw_dir / "WID_countries.csv"
        if not countries_path.exists():
            self.fetch_countries_csv()
        geo_names = self._read_countries_map(countries_path)
        with dest.open(encoding="utf-8") as fh:
            reader = csv.DictReader(fh, delimiter=";")
            rows = list(reader)
        if percentiles is None:
            percentiles = DEFAULT_PERCENTILES
        obs = self.filter_data_rows(
            rows,
            prefixes=tuple(prefixes or DEFAULT_CONCEPT_PREFIXES),
            suffix=suffix or DEFAULT_AGE_POP_SUFFIX,
            percentiles=percentiles,
            year_start=self.settings.year_start,
            year_end=self.settings.year_end,
            download_time=utc_now_iso(),
            url=url,
            geo_name_by_alpha2=geo_names,
        )
        return obs, dest

    def smoke(self) -> CollectorResult:
        try:
            countries = self.fetch_countries_csv()
            # Small live pull: US file filtered (not full zip).
            obs, raw = self.ingest_country_file("US")
            paths = self.writer.write(
                self.source_id,
                "smoke_US_filtered",
                obs,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code="adiinc*/sdiinc*/aptinc*/sptinc*/shweal*/ahweal*",
                    definition="WID smoke filtered US adults equal-split",
                    url=f"{self.bulk_base_url}/WID_data_US.csv",
                    year=f"{self.settings.year_start}-{self.settings.year_end}",
                ),
            )
            paths["countries"] = countries
            paths["raw_us"] = raw
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"WID smoke OK ({len(obs)} filtered US obs from 2000+)",
                artifacts=paths,
                stats={"observations": len(obs), "countries_file": str(countries)},
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("WID smoke failed")
            return CollectorResult(self.source_id, False, f"WID smoke failed: {exc}")

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        prefixes = kwargs.get("prefixes") or DEFAULT_CONCEPT_PREFIXES
        suffix = kwargs.get("suffix") or DEFAULT_AGE_POP_SUFFIX
        percentiles = kwargs.get("percentiles")
        if percentiles is not None and not isinstance(percentiles, frozenset):
            percentiles = frozenset(percentiles)

        if mode in {"bulk_filtered", "bulk"}:
            try:
                countries = self.fetch_countries_csv()
                zip_path, cache_hit = self.download_all_data_zip(
                    use_cache=bool(kwargs.get("use_cache", True))
                )
                countries_filter = kwargs.get("countries")
                if countries_filter:
                    countries_filter = {c.upper() for c in countries_filter}
                obs, stats = self.ingest_zip(
                    zip_path,
                    prefixes=prefixes,
                    suffix=suffix,
                    percentiles=percentiles,
                    countries_filter=countries_filter,
                )
                paths = self.writer.write(
                    self.source_id,
                    "hefi_income_wealth_992j",
                    obs,
                    provenance=Provenance(
                        source=self.source_id,
                        indicator_code="wid_hefi_income_wealth",
                        definition=(
                            "Filtered WID bulk: income/wealth concepts, adults equal-split"
                        ),
                        url=self.all_data_url,
                        year=f"{self.settings.year_start}-{self.settings.year_end}",
                    ),
                )
                paths["zip"] = zip_path
                paths["countries"] = countries
                stats["cache_hit"] = cache_hit
                stats["zip_bytes"] = zip_path.stat().st_size if zip_path.exists() else 0
                return CollectorResult(
                    source_id=self.source_id,
                    ok=True,
                    message=(
                        f"WID bulk filtered OK ({stats['observations']} obs; "
                        f"{stats['members_used']} country files)"
                    ),
                    artifacts=paths,
                    stats=stats,
                )
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("WID bulk collect failed")
                return CollectorResult(
                    self.source_id, False, f"WID bulk collect failed: {exc}"
                )

        if mode == "countries":
            codes = [c.upper() for c in (kwargs.get("countries") or ["US"])]
            ckpt = self.checkpoint("countries_selected")
            per: dict[str, Any] = {}
            all_obs: list[Observation] = []
            for code in codes:
                if ckpt.is_done(code) and not kwargs.get("force"):
                    per[code] = {"status": "skipped_checkpoint"}
                    continue
                try:
                    obs, raw = self.ingest_country_file(
                        code, prefixes=prefixes, suffix=suffix, percentiles=percentiles
                    )
                    all_obs.extend(obs)
                    ckpt.mark_done(code, {"observations": len(obs), "raw": str(raw)})
                    per[code] = {"status": "ok", "observations": len(obs)}
                except Exception as exc:  # noqa: BLE001
                    ckpt.mark_failed(code, str(exc))
                    per[code] = {"status": "error", "error": str(exc)}
            paths = {}
            if all_obs:
                paths = self.writer.write(
                    self.source_id,
                    "hefi_income_wealth_992j_selected",
                    all_obs,
                    provenance=Provenance(
                        source=self.source_id,
                        indicator_code="wid_hefi_income_wealth_selected",
                        url=self.bulk_base_url,
                        year=f"{self.settings.year_start}-{self.settings.year_end}",
                    ),
                )
            failed = [c for c, s in per.items() if s.get("status") == "error"]
            return CollectorResult(
                source_id=self.source_id,
                ok=len(failed) == 0,
                message=f"WID countries collect ({len(all_obs)} obs)",
                artifacts=paths,
                stats={"per_country": per, "observations": len(all_obs), "failed": failed},
            )

        return super().collect(**kwargs)
