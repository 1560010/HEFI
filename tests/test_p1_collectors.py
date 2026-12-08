"""Offline unit checks for P1 collectors (no network)."""

from __future__ import annotations

import io

import pandas as pd

from hefi.collectors.bis import BISCollector, DSR_HOUSEHOLD
from hefi.config import load_settings
from hefi.utils.geo import iso2_to_iso3


def test_iso2_to_iso3_manual_and_wb():
    settings = load_settings()
    geo = settings.deliverables_dir / "geography.csv"
    assert iso2_to_iso3("US", geo) == "USA"
    assert iso2_to_iso3("UK", geo) == "GBR"
    assert iso2_to_iso3("EL", geo) == "GRC"
    assert iso2_to_iso3("USA", geo) == "USA"


def test_bis_dsr_household_filter_and_year():
    settings = load_settings()
    collector = BISCollector(settings)
    csv_text = """FREQ,BORROWERS_CTY,DSR_BORROWERS,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,TITLE_TS,OBS_STATUS
Q,US,H,2019-Q4,15.1,367,United States - Households,A
Q,US,H,2020-Q1,14.9,367,United States - Households,A
Q,US,P,2020-Q1,20.0,367,United States - Private,A
Q,BR,P,2020-Q1,22.0,367,Brazil - Private,A
Q,US,H,1999-Q4,10.0,367,United States - Households,A
"""
    obs = collector.rows_from_dsr(csv_text, url="https://example.test/WS_DSR")
    assert all(o.indicator_code == "WS_DSR:H" for o in obs)
    assert all(DSR_HOUSEHOLD in o.notes for o in obs)
    years = {o.year for o in obs}
    assert 1999 not in years  # below HEFI window
    assert 2020 in years
    assert {o.geo_code for o in obs} == {"USA"}
    assert "debt_service_NOT_stock" in obs[0].notes
    collector.close()


def test_bis_aux_tags_forbidden_as_dsr():
    settings = load_settings()
    collector = BISCollector(settings)
    csv_text = """FREQ,BORROWERS_CTY,TC_BORROWERS,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,TITLE_TS,OBS_STATUS
Q,DE,H,2020-Q4,100.0,USD,Germany HH,A
Q,DE,C,2020-Q4,999.0,USD,Germany Corporations,A
"""
    obs = collector.rows_from_aux("WS_TC", csv_text, url="https://example.test/WS_TC")
    assert len(obs) == 1
    assert obs[0].geo_code == "DEU"
    assert "FORBIDDEN_as_debt_service" in obs[0].notes
    collector.close()
