"""World Bank Poverty and Inequality Platform (P1).

Prefer survey rows (`is_interpolated=false`). Interpolated rows are retained
only when explicitly requested and always flagged in obs_status/notes.
"""

from __future__ import annotations

import json
from typing import Any

from hefi.collectors import register
from hefi.collectors.base import BaseCollector, CollectorResult
from hefi.utils.output import Observation, Provenance, utc_now_iso

# Metrics to unpivot into long observation form for HEFI D5 / D2 checks.
METRIC_FIELDS: tuple[str, ...] = (
    "gini",
    "mean",
    "median",
    "mld",
    "polarization",
    "headcount",
    "poverty_gap",
    "decile1",
    "decile2",
    "decile3",
    "decile4",
    "decile5",
    "decile6",
    "decile7",
    "decile8",
    "decile9",
    "decile10",
)


@register
class WorldBankPIPCollector(BaseCollector):
    source_id = "wb_pip"
    priority = "P1"

    @property
    def base_url(self) -> str:
        return str(self.source_cfg.get("base_url", "https://api.worldbank.org/pip/v1")).rstrip(
            "/"
        )

    def fetch_pip(
        self,
        *,
        country: str = "all",
        year: str = "all",
        fill_gaps: bool = False,
        format: str = "json",
    ) -> tuple[list[dict[str, Any]], str]:
        url = f"{self.base_url}/pip"
        params = {
            "country": country,
            "year": year,
            "format": format,
            "fill_gaps": str(fill_gaps).lower(),
        }
        cache_key = f"pip:{country}:{year}:fill_gaps={fill_gaps}"
        payload = self.http.get_json(url, params=params, cache_key=cache_key)
        if not isinstance(payload, list):
            raise RuntimeError(f"Unexpected PIP payload type: {type(payload)}")
        raw_path = self.raw_dir / f"pip_{country}_{year}_fill{int(fill_gaps)}.json"
        # Persist raw (may be ~2MB for country=all).
        raw_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload, f"{url}?country={country}&year={year}&fill_gaps={str(fill_gaps).lower()}"

    def rows_from_pip(
        self,
        records: list[dict[str, Any]],
        *,
        url: str,
        keep_interpolated: bool = True,
    ) -> list[Observation]:
        download_time = utc_now_iso()
        out: list[Observation] = []
        for rec in records:
            year_raw = rec.get("reporting_year") or rec.get("survey_year")
            try:
                year = int(year_raw)
            except (TypeError, ValueError):
                continue
            if year < self.settings.year_start or year > self.settings.year_end:
                continue
            is_interp = bool(rec.get("is_interpolated"))
            if is_interp and not keep_interpolated:
                continue
            geo = str(rec.get("country_code") or "").upper()
            geo_name = str(rec.get("country_name") or "")
            welfare = str(rec.get("welfare_type") or "")
            reporting_level = str(rec.get("reporting_level") or "")
            estimation = str(rec.get("estimation_type") or "")
            flag = "interpolated" if is_interp else "survey"
            base_notes = (
                f"is_interpolated={is_interp};welfare_type={welfare};"
                f"reporting_level={reporting_level};estimation_type={estimation};"
                f"survey_year={rec.get('survey_year')};"
                f"poverty_line={rec.get('poverty_line')}"
            )
            for field in METRIC_FIELDS:
                val = rec.get(field)
                if val is None:
                    continue
                try:
                    value = float(val)
                except (TypeError, ValueError):
                    continue
                out.append(
                    Observation(
                        source=self.source_id,
                        indicator_code=f"pip:{field}",
                        geo_code=geo,
                        geo_name=geo_name,
                        year=year,
                        value=value,
                        unit="",
                        definition=f"PIP {field} ({flag})",
                        freq="A",
                        obs_status=flag,
                        notes=base_notes,
                        download_time=download_time,
                        url=url,
                    )
                )
        return out

    def smoke(self) -> CollectorResult:
        try:
            payload, url = self.fetch_pip(country="COL", year="2020", fill_gaps=False)
            obs = self.rows_from_pip(payload, url=url, keep_interpolated=True)
            paths = self.writer.write(
                self.source_id,
                "smoke_COL_2020",
                obs,
                provenance=Provenance(
                    source=self.source_id,
                    indicator_code="pip:*",
                    url=url,
                    year="2020",
                ),
            )
            return CollectorResult(
                source_id=self.source_id,
                ok=True,
                message=f"PIP smoke OK ({len(obs)} metric rows for COL 2020)",
                artifacts=paths,
                stats={"api_rows": len(payload), "observations": len(obs)},
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("PIP smoke failed")
            return CollectorResult(self.source_id, False, f"PIP smoke failed: {exc}")

    def collect(self, **kwargs: Any) -> CollectorResult:
        mode = kwargs.get("mode", "smoke")
        if mode == "smoke":
            return self.smoke()
        if mode in {"survey", "all", "full"}:
            fill_gaps = bool(kwargs.get("fill_gaps", False))
            # Default: keep interpolated rows in a separate dataset when fill_gaps true;
            # for survey mode, fill_gaps=false yields survey-only from API.
            try:
                payload, url = self.fetch_pip(
                    country=str(kwargs.get("country", "all")),
                    year=str(kwargs.get("year", "all")),
                    fill_gaps=fill_gaps,
                )
                survey = [r for r in payload if not r.get("is_interpolated")]
                interpolated = [r for r in payload if r.get("is_interpolated")]
                survey_obs = self.rows_from_pip(survey, url=url, keep_interpolated=False)
                paths = self.writer.write(
                    self.source_id,
                    "pip_survey",
                    survey_obs,
                    provenance=Provenance(
                        source=self.source_id,
                        indicator_code="pip:survey",
                        definition="PIP survey rows only (is_interpolated=false)",
                        url=url,
                        year=f"{self.settings.year_start}-{self.settings.year_end}",
                    ),
                )
                interp_obs: list[Observation] = []
                if fill_gaps or kwargs.get("write_interpolated"):
                    interp_obs = self.rows_from_pip(
                        interpolated, url=url, keep_interpolated=True
                    )
                    if interp_obs:
                        paths_i = self.writer.write(
                            self.source_id,
                            "pip_interpolated",
                            interp_obs,
                            provenance=Provenance(
                                source=self.source_id,
                                indicator_code="pip:interpolated",
                                definition="PIP interpolated — NOT observed survey",
                                url=url,
                                year=f"{self.settings.year_start}-{self.settings.year_end}",
                            ),
                        )
                        paths["interpolated_parquet"] = paths_i.get("parquet")  # type: ignore[assignment]
                return CollectorResult(
                    source_id=self.source_id,
                    ok=True,
                    message=(
                        f"PIP collect OK (survey_obs={len(survey_obs)}; "
                        f"api_rows={len(payload)}; interpolated_api={len(interpolated)})"
                    ),
                    artifacts=paths,
                    stats={
                        "api_rows": len(payload),
                        "survey_api_rows": len(survey),
                        "interpolated_api_rows": len(interpolated),
                        "survey_observations": len(survey_obs),
                        "interpolated_observations": len(interp_obs),
                        "fill_gaps": fill_gaps,
                        "url": url,
                        "countries_survey": len(
                            {r.get("country_code") for r in survey}
                        ),
                    },
                )
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("PIP collect failed")
                return CollectorResult(
                    self.source_id, False, f"PIP collect failed: {exc}"
                )
        return super().collect(**kwargs)
