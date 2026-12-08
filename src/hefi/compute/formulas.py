"""Formula IDs and locked constants for Basic HEFI dimensional metrics."""

from __future__ import annotations

# Locked Phase 2 decisions (2026-12-08): Basic only; H_ref=40; D5=Gini primary.
H_REF_PAID_HOURS = 40.0

D2_PROXY_DISCLAIMER = (
    "国民账户代理，非家庭可支配剩余 / National-accounts proxy, "
    "not household disposable surplus"
)

FORMULA_IDS = {
    "D1-A": {
        "name": "RealHourlyEarnings",
        "expression": "EAR_EHRA / FP.CPI.TOTL",
        "tier": "hourly",
        "role": "direct",
        "level": "Basic",
    },
    "D1-B": {
        "name": "RealMonthlyEarnings",
        "expression": "EAR_EMTA / FP.CPI.TOTL",
        "tier": "monthly",
        "role": "direct",
        "level": "Basic",
    },
    "D1-C": {
        "name": "RealOECDWage",
        "expression": "DSD_EARNINGS@AV_AN_WAGE (USD PPP constant; do not re-deflate with WDI CPI)",
        "tier": "oecd_annual",
        "role": "direct",
        "level": "Basic",
    },
    "D2-B": {
        "name": "SurplusProxy_NA",
        "expression": "1 - NE.CON.PRVT.PC.KD / NY.ADJ.NNTY.PC.KD",
        "tier": "na_proxy",
        "role": "proxy",
        "level": "Basic",
        "disclaimer": D2_PROXY_DISCLAIMER,
    },
    "D3-EMP": {
        "name": "EmploymentBuffer",
        "expression": "1 - unemployment_rate/100 (ILO UNE preferred; else WDI modeled)",
        "tier": "panel_employment",
        "role": "direct_or_proxy",
        "level": "Basic",
    },
    "D3-QUAL": {
        "name": "EmploymentQuality",
        "expression": "panel: vulnerable_emp_share; wage_salaried_share (not fused)",
        "tier": "panel_quality",
        "role": "proxy",
        "level": "Basic",
    },
    "D3-NET": {
        "name": "SafetyNetCoverage",
        "expression": "ILO SDG_0131 social protection coverage % (not fused)",
        "tier": "panel_safety_net",
        "role": "proxy",
        "level": "Basic",
    },
    "D4-A": {
        "name": "TimeFreedom",
        "expression": f"1 - HOW_TEMP / {H_REF_PAID_HOURS:g} (paid hours only)",
        "tier": "paid_hours",
        "role": "direct",
        "level": "Basic",
    },
    "D5-B": {
        "name": "Gini",
        "expression": "SI.POV.GINI (WDI primary)",
        "tier": "gini_primary",
        "role": "direct",
        "level": "Basic",
    },
    "D5-SAT-BOT20": {
        "name": "IncomeShareBottom20",
        "expression": "SI.DST.FRST.20 (satellite)",
        "tier": "satellite",
        "role": "direct",
        "level": "Basic",
    },
    "D5-SAT-TOP10": {
        "name": "IncomeShareTop10",
        "expression": "SI.DST.10TH.10 (satellite)",
        "tier": "satellite",
        "role": "direct",
        "level": "Basic",
    },
}

# Indicators never used as disposable income / labor purchasing power substitutes.
FORBIDDEN_AS_Y_D = frozenset(
    {
        "NY.GDP.PCAP.PP.KD",
        "NY.GDP.PCAP.KD.ZG",
        "NY.GDP.PCAP.CD",
        "SL.GDP.PCAP.EM.KD",
    }
)

FORBIDDEN_AS_DSR = frozenset({"WS_TC", "NY.GNS.ICTR.ZS"})
