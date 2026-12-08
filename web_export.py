import json
import math
import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))


def _sanitize(obj):
    if obj is None: return None
    if isinstance(obj, (bool, np.bool_)): return bool(obj)
    if isinstance(obj, (int, np.integer)): return int(obj)
    if isinstance(obj, (float, np.floating)):
        value = float(obj); return value if math.isfinite(value) else None
    if isinstance(obj, str): return obj
    if isinstance(obj, dict): return {str(k): _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)): return [_sanitize(v) for v in obj]
    return str(obj)


def _load_stock_metadata(csv_path):
    result = {}
    try:
        for _, row in pd.read_csv(csv_path, dtype=str).iterrows():
            ticker = str(row.get("yf_ticker", "")).strip()
            if ticker and ticker != "nan":
                result[ticker] = (str(row.get("Company Name", ticker)), str(row.get("Primary Exchange", "NSE")))
    except Exception:
        pass
    return result


def _compute_rsi14(close):
    delta = close.diff(); gain = delta.clip(lower=0); loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, min_periods=14, adjust=False).mean(); avg_loss = loss.ewm(alpha=1/14, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return (100 - 100/(1+rs)).where(avg_loss != 0, np.where(avg_gain > 0, 100, 50))


def _export_price_json(symbol, ohlcv_dir, prices_dir):
    path = os.path.join(ohlcv_dir, f"{symbol}.csv")
    if not os.path.exists(path): return False
    try:
        raw = pd.read_csv(path, index_col=0); close = pd.to_numeric(raw["Close"], errors="coerce").dropna()
        if close.empty: return False
        def col(name, fill): return pd.to_numeric(raw[name], errors="coerce").reindex(close.index).fillna(fill) if name in raw else pd.Series(fill, index=close.index)
        open_s, high, low = col("Open", close), col("High", close), col("Low", close)
        volume = col("Volume", 0)
        tail = close.index[-250:]; sma20, sma50, rsi = close.rolling(20).mean(), close.rolling(50).mean(), _compute_rsi14(close)
        payload = {"symbol": symbol, "dates": [str(x)[:10] for x in tail], "open": [_sanitize(round(x,2)) for x in open_s.loc[tail]], "high": [_sanitize(round(x,2)) for x in high.loc[tail]], "low": [_sanitize(round(x,2)) for x in low.loc[tail]], "close": [_sanitize(round(x,2)) for x in close.loc[tail]], "volume": [int(x) if math.isfinite(float(x)) else 0 for x in volume.loc[tail]], "sma20": [_sanitize(round(x,2)) for x in sma20.loc[tail]], "sma50": [_sanitize(round(x,2)) for x in sma50.loc[tail]], "rsi14": [_sanitize(round(x,2)) for x in rsi.loc[tail]]}
        with open(os.path.join(prices_dir, f"{symbol}.json"), "w", encoding="utf-8") as f: json.dump(payload, f, separators=(",", ":"))
        return True
    except Exception:
        return False


def export_dashboard(dashboard_data, candidates=None, out_dir=None):
    project_root = os.path.dirname(os.path.abspath(__file__))
    out_dir = out_dir or os.path.join(project_root, "web", "data")
    prices_dir = os.path.join(out_dir, "prices"); os.makedirs(prices_dir, exist_ok=True)
    metadata = _load_stock_metadata(os.path.join(project_root, "all_stocks.csv"))
    def meta(symbol): return metadata.get(symbol, (symbol, "BSE" if str(symbol).endswith(".BO") else "NSE"))

    def signal(s):
        symbol = s.get("symbol", ""); company, exchange = meta(symbol)
        return {"symbol": symbol, "company": company, "exchange": exchange, "action": s.get("action", "HOLD"), "status": "Available", "price": s.get("price"), "strength": s.get("strength", s.get("score", 0)), "raw_score": s.get("raw_score", 0), "components": s.get("components"), "reason": s.get("reason", ""), "dcf_status": s.get("dcf", s.get("dcf_status", "N/A")), "dcf_applicable": bool(s.get("dcf_applicable", False)), "dcf_state": s.get("dcf_state", "not_applicable"), "intrinsic_value": s.get("intrinsic_value"), "upside_to_dcf": s.get("upside_to_dcf"), "margin_of_safety": s.get("margin_of_safety"), "ml_dir": s.get("ml_dir", "HOLD"), "ml_conf": s.get("ml_conf", 0), "ml_status": s.get("ml_status"), "rsi": s.get("rsi"), "sm": s.get("sm", "Neutral"), "volume": s.get("volume"), "rvol": s.get("rvol"), "vol_status": s.get("vol_status", "Unavailable"), "analysis_status": s.get("analysis_status", {}), "coverage": s.get("coverage", 0), "partial": bool(s.get("partial", False)), "exit_rule": s.get("exit_rule"), "entry_type": s.get("entry_type"), "entry_price": s.get("entry_price"), "exit_level": s.get("exit_level"), "stop_loss": s.get("stop_loss"), "risk_distance": s.get("risk_distance"), "trailing_stop_activation": s.get("trailing_stop_activation"), "trailing_stop": s.get("trailing_stop"), "take_profit": s.get("take_profit"), "funded": bool(s.get("funded", False)), "funded_note": s.get("funded_note"), "unfunded_reason": s.get("unfunded_reason"), "qty": int(s.get("qty", 0) or 0), "allocation": s.get("allocation", 0), "rank": s.get("rank"), "side": "SHORT" if s.get("action") == "SELL" else "LONG" if s.get("action") == "BUY" else "NONE", "position_intent": "HYPOTHETICAL_SHORT_SELL" if s.get("action") == "SELL" else "LONG_ENTRY" if s.get("action") == "BUY" else "NO_POSITION"}

    raw_signals = dashboard_data.get("undervalued_signals", []) + dashboard_data.get("fair_value_signals", []) + dashboard_data.get("overvalued_signals", [])
    # Deduplicate by symbol while retaining all action types and DCF states.
    all_signals = [signal(s) for s in {s.get("symbol"): s for s in raw_signals}.values()]
    all_stocks = []
    for stock in dashboard_data.get("all_stocks", []):
        symbol = stock.get("symbol", ""); company, exchange = meta(symbol)
        all_stocks.append({**stock, "company": company, "exchange": exchange, "signal": stock.get("signal", stock.get("action", "HOLD"))})
    recommendations = [signal(s) for s in dashboard_data.get("recs", [])[:10]]
    positions = []
    for p in dashboard_data.get("positions", []):
        company, exchange = meta(p.get("symbol", "")); positions.append({**p, "company": company, "exchange": exchange, "side": "LONG", "allocation": p.get("alloc", 0)})

    signals_by_dcf = {"undervalued": [s for s in all_signals if s.get("dcf_status") == "Undervalued"], "fair_value": [s for s in all_signals if s.get("dcf_status") in ("Fair Value", "Not Applicable", "Failed")], "overvalued": [s for s in all_signals if s.get("dcf_status") == "Overvalued"]}
    portfolio = {"capital": dashboard_data.get("capital", 0), "long_deployed": dashboard_data.get("long_deployed", 0), "short_deployed": 0, "remaining": dashboard_data.get("remaining", 0), "longs": len(positions), "shorts": 0, "edge_score": dashboard_data.get("edge_score", 0)}
    payload = _sanitize({"meta": {"generated_at": datetime.now(IST).isoformat(), "scan_seconds": dashboard_data.get("scan_seconds"), "universe_size": dashboard_data.get("universe_size", 0), "scanned_count": dashboard_data.get("scanned_count", 0), "all_stocks_count": len(all_stocks), "dcf_coverage": dashboard_data.get("dcf_coverage", 0), "dcf_computed": dashboard_data.get("dcf_computed", 0), "dcf_not_applicable": dashboard_data.get("dcf_not_applicable", 0), "funded_count": dashboard_data.get("funded_count", 0), "unfunded_count": dashboard_data.get("unfunded_count", 0), "engine_used": dashboard_data.get("engine_used"), "market_state": dashboard_data.get("market_state"), "holidays": dashboard_data.get("holidays", []), "data_as_of": dashboard_data.get("data_as_of"), "is_stale": dashboard_data.get("is_stale", False), "scan_stats": dashboard_data.get("scan_stats", {}), "coverage": dashboard_data.get("coverage", {})}, "market": {"vix": dashboard_data.get("vix"), "vix_status": "Available" if dashboard_data.get("vix") is not None else "Unavailable", "breadth": dashboard_data.get("breadth"), "trend": next((str(t[0]) for t in dashboard_data.get("tags", []) if "TREND" in str(t[0]).upper() or "RANG" in str(t[0]).upper()), "Unavailable"), "volatility": next((str(t[0]) for t in dashboard_data.get("tags", []) if "VOL" in str(t[0]).upper()), "Unavailable")}, "portfolio": portfolio, "recommendations": recommendations, "positions": positions, "all_stocks": all_stocks, "all_signals": all_signals, "signals": signals_by_dcf, "indicators": dashboard_data.get("indicators", []), "volume_pulse": dashboard_data.get("volume_pulse", [])})
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "dashboard.json"), "w", encoding="utf-8") as f: json.dump(payload, f, indent=2, allow_nan=False)

    symbols = {s["symbol"] for s in all_signals} | {"^NSEI"}
    exported = sum(_export_price_json(symbol, os.path.join(project_root, "data", "ohlcv"), prices_dir) for symbol in symbols)
    return {"dashboard_path": os.path.join(out_dir, "dashboard.json"), "price_files": exported, "signal_count": len(all_signals), "stock_count": len(all_stocks)}
