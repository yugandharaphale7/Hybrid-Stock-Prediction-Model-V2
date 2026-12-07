import json
import os

import numpy as np


def _calculate_dynamic_wacc(vix):
    """Return the documented WACC bands; None uses the base assumption without inventing a VIX value."""
    base_wacc = 0.11
    if vix is None:
        return base_wacc
    if vix > 20:
        return base_wacc + 0.02
    if vix > 15:
        return base_wacc + 0.01
    return base_wacc


def _not_applicable(symbol, current_price, note):
    return {
        "symbol": symbol,
        "intrinsic_value": None,
        "current_price": current_price,
        "status": "Not Applicable",
        "margin_of_safety": None,
        "dcf_applicable": False,
        "dcf_note": note,
    }


def run_dcf_from_local(symbol, current_price, folder="data/fundamentals", info_override=None, vix=None):
    try:
        if info_override is not None:
            info = info_override
        else:
            info_path = os.path.join(folder, f"{symbol}_info.json")
            if not os.path.exists(info_path):
                return _not_applicable(symbol, current_price, "fundamentals unavailable")
            with open(info_path, encoding="utf-8") as f:
                info = json.load(f)

        ocf = float(info.get("operatingCashflow") or 0)
        capex = abs(float(info.get("capitalExpenditures") or 0))
        fcf = ocf - capex
        shares = float(info.get("sharesOutstanding") or 0)
        debt = float(info.get("totalDebt") or 0)
        cash = float(info.get("totalCash") or 0)
        if fcf <= 0 or shares <= 0 or current_price <= 0:
            return _not_applicable(symbol, current_price, "non-positive FCF or missing shares")

        fcf_yield = fcf / (current_price * shares)
        growth_rate = float(np.clip(fcf_yield * 0.5, 0.05, 0.15))
        discount_rate = _calculate_dynamic_wacc(vix)
        terminal_growth = 0.05
        projection_years = 5
        if discount_rate <= terminal_growth:
            return _not_applicable(symbol, current_price, "invalid discount assumptions")

        projected_fcfs = [fcf * (1 + growth_rate) ** period for period in range(1, projection_years + 1)]
        # Each projected FCF is discounted in its own period.
        pv_fcfs = sum(projected / (1 + discount_rate) ** period for period, projected in enumerate(projected_fcfs, 1))
        terminal_value = (projected_fcfs[-1] * (1 + terminal_growth)) / (discount_rate - terminal_growth)
        pv_terminal = terminal_value / (1 + discount_rate) ** projection_years
        equity_value = pv_fcfs + pv_terminal - (debt - cash)
        intrinsic_value = equity_value / shares
        if not np.isfinite(intrinsic_value) or intrinsic_value <= 0:
            return {
                "symbol": symbol, "intrinsic_value": None, "current_price": current_price,
                "status": "Failed", "margin_of_safety": None, "dcf_applicable": True,
                "dcf_note": "non-positive equity value",
            }

        margin = (intrinsic_value - current_price) / intrinsic_value
        status = "Undervalued" if margin > 0.15 else "Overvalued" if margin < -0.15 else "Fair Value"
        return {
            "symbol": symbol,
            "intrinsic_value": round(float(intrinsic_value), 2),
            "current_price": current_price,
            "status": status,
            "margin_of_safety": round(float(margin), 4),
            "dcf_applicable": True,
            "dcf_note": None,
            "vix_available": vix is not None,
            "discount_rate": discount_rate,
            "terminal_growth": terminal_growth,
        }
    except Exception as exc:
        return _not_applicable(symbol, current_price, f"failed: {type(exc).__name__}")
