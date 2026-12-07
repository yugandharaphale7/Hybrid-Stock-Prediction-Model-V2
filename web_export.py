import json
import math
import os
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd


IST = timezone(timedelta(hours=5, minutes=30))


def _sanitize(obj):
    """Recursively convert numpy types and replace NaN/Inf with None for strict JSON."""
    if obj is None:
        return None
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        val = float(obj)
        return val if math.isfinite(val) else None
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return {str(k): _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    return str(obj)


def _load_stock_metadata(csv_path="all_stocks.csv"):
    """Load symbol -> (company_name, exchange) mapping from all_stocks.csv."""
    meta = {}
    if not os.path.exists(csv_path):
        return meta
    try:
        df = pd.read_csv(csv_path, dtype=str)
        for _, row in df.iterrows():
            ticker = str(row.get("yf_ticker", "")).strip()
            if not ticker or ticker == "nan":
                continue
            name = str(row.get("Company Name", "")).strip()
            exch = str(row.get("Primary Exchange", "")).strip()
            meta[ticker] = (
                name if name and name != "nan" else ticker,
                exch if exch and exch != "nan" else ("BSE" if ticker.endswith(".BO") else "NSE"),
            )
    except Exception:
        pass
    return meta


def _compute_rsi14(close_series):
    delta = close_series.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    # When avg_loss == 0 and avg_gain > 0, RSI is 100; when both 0, 50
    rsi = rsi.where(avg_loss != 0.0, np.where(avg_gain > 0.0, 100.0, 50.0))
    return rsi


def _export_price_json(symbol, ohlcv_dir, prices_dir):
    csv_path = os.path.join(ohlcv_dir, f"{symbol}.csv")
    if not os.path.exists(csv_path):
        return False
    try:
        raw = pd.read_csv(csv_path, index_col=0)
        if "Close" not in raw.columns:
            return False
        df = raw.copy()
        df["Close"] = pd.to_numeric(df["Close"], errors="coerce")
        df = df.dropna(subset=["Close"])
        if df.empty:
            return False

        close = df["Close"].astype(float)
        open_s = pd.to_numeric(df["Open"], errors="coerce").fillna(close) if "Open" in df.columns else close
        high_s = pd.to_numeric(df["High"], errors="coerce").fillna(close) if "High" in df.columns else close
        low_s = pd.to_numeric(df["Low"], errors="coerce").fillna(close) if "Low" in df.columns else close
        vol_s = pd.to_numeric(df["Volume"], errors="coerce").fillna(0) if "Volume" in df.columns else pd.Series(0, index=df.index)

        sma20 = close.rolling(20).mean()
        sma50 = close.rolling(50).mean()
        rsi14 = _compute_rsi14(close)

        tail_idx = df.index[-250:]
        payload = {
            "symbol": symbol,
            "dates": [str(d)[:10] for d in tail_idx],
            "open": [_sanitize(round(v, 2)) for v in open_s.loc[tail_idx].tolist()],
            "high": [_sanitize(round(v, 2)) for v in high_s.loc[tail_idx].tolist()],
            "low": [_sanitize(round(v, 2)) for v in low_s.loc[tail_idx].tolist()],
            "close": [_sanitize(round(v, 2)) for v in close.loc[tail_idx].tolist()],
            "volume": [int(v) if math.isfinite(v) else 0 for v in vol_s.loc[tail_idx].tolist()],
            "sma20": [_sanitize(round(v, 2)) for v in sma20.loc[tail_idx].tolist()],
            "sma50": [_sanitize(round(v, 2)) for v in sma50.loc[tail_idx].tolist()],
            "rsi14": [_sanitize(round(v, 2)) for v in rsi14.loc[tail_idx].tolist()],
        }

        out_path = os.path.join(prices_dir, f"{symbol}.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, separators=(",", ":"))
        return True
    except Exception:
        return False


def export_dashboard(dashboard_data, candidates=None, out_dir="web/data"):
    """Export terminal dashboard data and price histories to JSON for the web UI."""
    os.makedirs(out_dir, exist_ok=True)
    prices_dir = os.path.join(out_dir, "prices")
    os.makedirs(prices_dir, exist_ok=True)

    stock_meta = _load_stock_metadata("all_stocks.csv")

    def _meta_for(sym):
        if sym in stock_meta:
            return stock_meta[sym]
        return sym, ("BSE" if str(sym).endswith(".BO") else "NSE")

    tags = dashboard_data.get("tags", [])
    trend = "N/A"
    volatility = "N/A"
    market_open = False
    for tag in tags:
        lbl = str(tag[0] if isinstance(tag, (list, tuple)) else tag).upper()
        if lbl == "LIVE":
            market_open = True
        elif "TREND" in lbl or "RANG" in lbl:
            trend = lbl
        elif "VOL" in lbl:
            volatility = lbl

    capital = float(dashboard_data.get("capital", 0) or 0)
    long_dep = float(dashboard_data.get("long_deployed", 0) or 0)
    short_dep = float(dashboard_data.get("short_deployed", 0) or 0)
    remaining = float(dashboard_data.get("remaining", 0) or 0)
    long_pos = dashboard_data.get("positions", [])
    short_pos = dashboard_data.get("short_positions", [])

    def _serialize_signal(s):
        sym = s.get("symbol", "")
        comp_name, exch = _meta_for(sym)
        return {
            "symbol": sym,
            "company": comp_name,
            "exchange": exch,
            "action": s.get("action", "HOLD"),
            "price": s.get("price"),
            "strength": s.get("strength", s.get("score", 0)),
            "raw_score": s.get("raw_score", 0),
            "components": s.get("components"),
            "dcf_status": s.get("dcf", "N/A"),
            "dcf_applicable": bool(s.get("dcf_applicable", False)),
            "dcf_state": s.get("dcf_state", "not_applicable"),
            "intrinsic_value": s.get("intrinsic_value"),
            "upside_to_dcf": s.get("upside_to_dcf"),
            "margin_of_safety": s.get("margin_of_safety"),
            "ml_dir": s.get("ml_dir", "NEUTRAL"),
            "ml_conf": s.get("ml_conf", 0),
            "rsi": s.get("rsi"),
            "sm": s.get("sm", "Neutral"),
            "rvol": s.get("rvol", 1.0),
            "vol_status": s.get("vol_status", "Normal Volume"),
            "exit_rule": s.get("exit_rule", "FIXED 5D/2.5R"),
            "entry_type": s.get("entry_type"),
            "entry_price": s.get("entry_price"),
            "exit_level": s.get("exit_level"),
            "stop_loss": s.get("stop_loss"),
            "funded": bool(s.get("funded", False)),
            "funded_note": s.get("funded_note"),
            "unfunded_reason": s.get("unfunded_reason"),
            "qty": int(s.get("qty", 0) or 0),
            "allocation": s.get("allocation", 0),
            "rank": s.get("rank"),
        }

    undervalued_list = [_serialize_signal(s) for s in dashboard_data.get("undervalued_signals", [])]
    fair_list = [_serialize_signal(s) for s in dashboard_data.get("fair_value_signals", [])]
    overvalued_list = [_serialize_signal(s) for s in dashboard_data.get("overvalued_signals", [])]

    all_positions = []
    for p in list(long_pos) + list(short_pos):
        sym = p.get("symbol", "")
        comp_name, exch = _meta_for(sym)
        alloc = round(float(p.get("alloc", 0) or 0), 2)
        all_positions.append({
            "symbol": sym,
            "company": comp_name,
            "exchange": exch,
            "side": p.get("type", "LONG"),
            "qty": int(p.get("qty", 0) or 0),
            "cmp": p.get("cmp", p.get("entry")),
            "allocation": alloc,
            "pct_capital": round((alloc / capital * 100.0), 2) if capital > 0 else 0.0,
            "entry_type": p.get("entry_type"),
            "entry_price": p.get("entry_price"),
            "exit_rule": p.get("exit_rule"),
            "exit_level": p.get("exit_level"),
            "stop_loss": p.get("stop_loss"),
            "strength": p.get("strength"),
        })
    all_positions.sort(key=lambda x: x["allocation"], reverse=True)

    recommendations = []
    for r in dashboard_data.get("recs", [])[:10]:
        sym = r.get("symbol", "")
        comp_name, exch = _meta_for(sym)
        recommendations.append({
            "symbol": sym,
            "company": comp_name,
            "exchange": exch,
            "action": r.get("action"),
            "qty": int(r.get("qty", 0) or 0),
            "cmp": r.get("cmp", r.get("price")),
            "price": r.get("price"),
            "entry_type": r.get("entry_type"),
            "entry_price": r.get("entry_price"),
            "exit_rule": r.get("exit_rule"),
            "exit_level": r.get("exit_level"),
            "stop_loss": r.get("stop_loss", r.get("sl")),
            "strength": r.get("strength", r.get("score")),
            "reason": r.get("reason", ""),
            "components": r.get("components"),
            "dcf_status": r.get("dcf_status"),
            "dcf_applicable": bool(r.get("dcf_applicable", False)),
            "intrinsic_value": r.get("intrinsic_value"),
            "upside_to_dcf": r.get("upside_to_dcf"),
            "margin_of_safety": r.get("margin_of_safety"),
        })

    top_vol = sorted(dashboard_data.get("volume_pulse", []), key=lambda x: x.get("rvol", 0), reverse=True)[:20]
    vol_list = [
        {
            "symbol": v.get("symbol", ""),
            "company": _meta_for(v.get("symbol", ""))[0],
            "rvol": v.get("rvol", 1.0),
            "status": v.get("status", "Normal Volume"),
            "price_up": v.get("price_up"),
        }
        for v in top_vol
    ]

    top_ind = sorted(dashboard_data.get("indicators", []), key=lambda x: x.get("conf", 0), reverse=True)[:30]
    ind_list = [
        {
            "symbol": ind.get("symbol", ""),
            "company": _meta_for(ind.get("symbol", ""))[0],
            "rsi": ind.get("rsi"),
            "dir": ind.get("dir"),
            "conf": ind.get("conf"),
            "sm": ind.get("sm"),
        }
        for ind in top_ind
    ]

    payload = _sanitize({
        "meta": {
            "generated_at": datetime.now(IST).isoformat(),
            "scan_seconds": dashboard_data.get("scan_seconds"),
            "universe_size": dashboard_data.get("universe_size", dashboard_data.get("dcf_total", 0)),
            "scanned_count": dashboard_data.get("scanned_count", len(dashboard_data.get("indicators", []))),
            "dcf_coverage": dashboard_data.get("dcf_coverage", 0),
            "fundamentals_available": dashboard_data.get("fundamentals_available", dashboard_data.get("dcf_coverage", 0)),
            "dcf_computed": dashboard_data.get("dcf_computed", 0),
            "dcf_not_applicable": dashboard_data.get("dcf_not_applicable", 0),
            "funded_count": dashboard_data.get("funded_count", len(all_positions)),
            "unfunded_count": dashboard_data.get("unfunded_count", 0),
            "tab_counts": {
                "undervalued": len(undervalued_list),
                "fair_value_computed": sum(1 for s in fair_list if s.get("dcf_state") == "computed"),
                "no_dcf": sum(1 for s in fair_list if s.get("dcf_state") == "not_applicable"),
                "overvalued": len(overvalued_list),
            },
            "engine_used": dashboard_data.get("engine_used", "Random Forest"),
            "market_state": dashboard_data.get("market_state", "CLOSED - AFTER HOURS"),
            "holidays": dashboard_data.get("holidays", []),
            "data_as_of": dashboard_data.get("data_as_of"),
            "is_stale": bool(dashboard_data.get("is_stale", False)),
        },
        "market": {
            "vix": dashboard_data.get("vix"),
            "breadth": dashboard_data.get("breadth"),
            "trend": trend,
            "volatility": volatility,
            "market_open": market_open,
        },
        "portfolio": {
            "capital": capital,
            "long_deployed": long_dep,
            "short_deployed": short_dep,
            "remaining": remaining,
            "longs": len(long_pos),
            "shorts": len(short_pos),
            "edge_score": dashboard_data.get("edge_score", 0),
        },
        "recommendations": recommendations,
        "positions": all_positions,
        "signals": {
            "undervalued": undervalued_list,
            "fair_value": fair_list,
            "overvalued": overvalued_list,
        },
        "volume_pulse": vol_list,
        "indicators": ind_list,
    })

    dash_path = os.path.join(out_dir, "dashboard.json")
    try:
        json_text = json.dumps(payload, indent=2, allow_nan=False)
        json.loads(json_text)
        with open(dash_path, "w", encoding="utf-8") as f:
            f.write(json_text)
    except Exception as exc:
        print(f"Warning: dashboard.json validation failed: {exc}")

    # Export price JSONs for recommendations, positions, top 250 signals by strength, and ^NSEI
    all_sigs_sorted = sorted(
        undervalued_list + fair_list + overvalued_list,
        key=lambda s: float(s.get("strength") or 0),
        reverse=True,
    )
    target_symbols = {"^NSEI"}
    for r in recommendations:
        target_symbols.add(r["symbol"])
    for p in all_positions:
        target_symbols.add(p["symbol"])
    for s in all_sigs_sorted[:250]:
        target_symbols.add(s["symbol"])

    ohlcv_dir = "data/ohlcv"
    for sym in target_symbols:
        _export_price_json(sym, ohlcv_dir, prices_dir)
