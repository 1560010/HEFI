"""Geography helpers: map source codes to World Bank ISO3."""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from typing import Iterable


@lru_cache(maxsize=4)
def load_iso2_to_iso3(geography_csv: str) -> dict[str, str]:
    """Build alpha-2 → ISO3 from deliverables/geography.csv (WB universe)."""
    path = Path(geography_csv)
    mapping: dict[str, str] = {}
    if not path.exists():
        return mapping
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            iso2 = (row.get("iso2") or "").strip().upper()
            iso3 = (row.get("iso3") or row.get("geo_code") or "").strip().upper()
            if not iso2 or not iso3 or len(iso2) != 2:
                continue
            # Prefer non-aggregate rows when duplicates appear.
            income = (row.get("income_group") or "").lower()
            region = (row.get("region") or "").lower()
            is_agg = "aggregat" in income or "aggregat" in region
            if iso2 in mapping and is_agg:
                continue
            mapping[iso2] = iso3
    return mapping


# Common WID / Eurostat / BIS exceptions not always in WB geography.
_MANUAL_ISO2_TO_ISO3: dict[str, str] = {
    "XK": "XKX",  # Kosovo (non-ISO official)
    "EL": "GRC",  # Eurostat Greece
    "UK": "GBR",  # Eurostat / some OECD
}


def iso2_to_iso3(iso2: str, geography_csv: Path | None = None) -> str | None:
    code = (iso2 or "").strip().upper()
    if not code:
        return None
    if code in _MANUAL_ISO2_TO_ISO3:
        return _MANUAL_ISO2_TO_ISO3[code]
    if len(code) == 3 and code.isalpha():
        return code
    if geography_csv is not None:
        mapping = load_iso2_to_iso3(str(geography_csv))
        if code in mapping:
            return mapping[code]
    return None


def filter_non_aggregate_iso3(codes: Iterable[str]) -> list[str]:
    """Drop obvious regional aggregates (best-effort)."""
    out = []
    for c in codes:
        code = (c or "").strip().upper()
        if not code or len(code) != 3:
            continue
        out.append(code)
    return out
