import json
import math
import os
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

from dcf_engine import run_dcf_from_local
from risk_manager import MarketRegime


def main():
    data_dir = "data/ohlcv"
    fund_dir = "data/fundamentals"

    nifty_df = pd.read_csv(os.path.join(data_dir, "^NSEI.csv"), index_col=0)[["Close"]].astype(float)
    vix_path = os.path.join(data_dir, "^INDIAVIX.csv")
    vix_df = pd.read_csv(vix_path, index_col=0)[["Close"]].astype(float) if os.path.exists(vix_path) else None
    vix = MarketRegime.get_regime(nifty_df, vix_df, 50.0)["vix"]

    symbols = sorted(
        f.replace(".csv", "") for f in os.listdir(data_dir) if f.endswith(".csv") and not f.startswith("^")
    )

    scanned = 0
    computed = 0
    reasons = Counter()
    samples = defaultdict(list)
    exc_types = Counter()
    has_fcf_field = 0
    would_compute_if_capex_zero = 0

    for sym in symbols:
        fp = os.path.join(data_dir, f"{sym}.csv")
        try:
            df = pd.read_csv(fp, index_col=0)[["Close", "High", "Low", "Volume"]].astype(float)
        except Exception:
            continue
        if len(df) < 500:
            continue
        try:
            current_price = float(df["Close"].iloc[-1])
            if current_price <= 0:
                continue
        except Exception:
            continue

        scanned += 1
        info_path = os.path.join(fund_dir, f"{sym}_info.json")
        if not os.path.exists(info_path):
            reasons["JSON file missing"] += 1
            if len(samples["JSON file missing"]) < 5:
                samples["JSON file missing"].append(sym)
            continue

        try:
            with open(info_path, "r", encoding="utf-8") as f:
                info = json.load(f)
        except Exception as e:
            reasons["JSON invalid"] += 1
            exc_types[type(e).__name__] += 1
            if len(samples["JSON invalid"]) < 5:
                samples["JSON invalid"].append(sym)
            continue

        if info.get("freeCashflow") is not None:
            has_fcf_field += 1

        ocf_raw = info.get("operatingCashflow")
        capex_raw = info.get("capitalExpenditures")
        shares_raw = info.get("sharesOutstanding")

        res = run_dcf_from_local(sym, current_price, info_override=info, vix=vix)
        if res is None:
            # Check what exception occurred inside run_dcf_from_local
            try:
                ocf = info.get("operatingCashflow", 0)
                capex = abs(info.get("capitalExpenditures", 0))
                _ = ocf - capex
                reasons["exception inside run_dcf_from_local"] += 1
                exc_types["Other"] += 1
            except Exception as e:
                reasons["exception inside run_dcf_from_local"] += 1
                exc_types[type(e).__name__] += 1
            if len(samples["exception inside run_dcf_from_local"]) < 5:
                samples["exception inside run_dcf_from_local"].append(sym)

            # Check if treating missing capitalExpenditures as 0 would allow DCF to compute
            if capex_raw is None and ocf_raw is not None and not math.isnan(current_price) and current_price > 0:
                if shares_raw is not None and shares_raw > 0 and float(ocf_raw) > 0:
                    patched = dict(info)
                    patched["capitalExpenditures"] = 0
                    res2 = run_dcf_from_local(sym, current_price, info_override=patched, vix=vix)
                    if res2 and res2.get("dcf_applicable") and res2.get("dcf_note") != "non-positive equity value":
                        would_compute_if_capex_zero += 1
            continue

        if res.get("dcf_note") == "non-positive equity value":
            reasons["intrinsic value <= 0"] += 1
            if len(samples["intrinsic value <= 0"]) < 5:
                samples["intrinsic value <= 0"].append(sym)
            computed += 1
            continue

        if res.get("dcf_applicable"):
            computed += 1
            continue

        # Not applicable: classify exact reason
        if math.isnan(current_price):
            r = "last Close is NaN"
        elif ocf_raw is None:
            r = "operatingCashflow missing or None"
        elif capex_raw is None:
            r = "capitalExpenditures missing or None"
        elif shares_raw is None or shares_raw <= 0:
            r = "sharesOutstanding missing or <= 0"
        else:
            fcf = float(ocf_raw) - abs(float(capex_raw))
            r = "FCF <= 0" if fcf <= 0 else "other not applicable"

        reasons[r] += 1
        if len(samples[r]) < 5:
            samples[r].append(sym)

        if capex_raw is None and ocf_raw is not None and not math.isnan(current_price) and current_price > 0:
            if shares_raw is not None and shares_raw > 0 and float(ocf_raw) > 0:
                patched = dict(info)
                patched["capitalExpenditures"] = 0
                res2 = run_dcf_from_local(sym, current_price, info_override=patched, vix=vix)
                if res2 and res2.get("dcf_applicable") and res2.get("dcf_note") != "non-positive equity value":
                    would_compute_if_capex_zero += 1

    lines = [
        f"DCF Coverage Diagnosis (scanned={scanned}, dcf_computed={computed})",
        "=" * 76,
        f"{'Reason':<40} | {'Count':>6} | Sample Symbols (up to 5)",
        "-" * 76,
    ]
    for r, cnt in reasons.most_common():
        lines.append(f"{r:<40} | {cnt:>6} | {', '.join(samples[r])}")
    lines.append("-" * 76)
    lines.append(f"Exception types inside run_dcf_from_local: {dict(exc_types) if exc_types else 'None'}")
    lines.append(f"Stocks with freeCashflow field: {has_fcf_field}")
    lines.append(f"Would compute if missing capitalExpenditures treated as 0: {would_compute_if_capex_zero}")

    report = "\n".join(lines)
    print(report)
    with open("dcf_diagnosis.txt", "w", encoding="utf-8") as f:
        f.write(report + "\n")


if __name__ == "__main__":
    main()
