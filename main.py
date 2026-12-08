import json
import os
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from dashboard import BloombergTerminal
from decision_engine import DecisionEngine
from dcf_engine import run_dcf_from_local
from risk_manager import MarketRegime, RiskManager
from smart_money_engine import SmartMoneyEngine
from volume_engine import VolumeEngine

IST = timezone(timedelta(hours=5, minutes=30))
TOTAL_CAPITAL = 100000
MIN_PRICE_ROWS = 50
MIN_ML_ROWS = 200


def load_market_holidays(path="market_holidays.json"):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        values = raw if isinstance(raw, list) else raw.get("holidays", [])
        return [str(x).strip() for x in values if str(x).strip()]
    except Exception:
        return []


def market_status(now=None, holidays=None):
    holidays = set(holidays or load_market_holidays())
    now = datetime.now(IST) if now is None else now
    now = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
    if now.strftime("%Y-%m-%d") in holidays: return "CLOSED - HOLIDAY"
    if now.weekday() >= 5: return "CLOSED - WEEKEND"
    hm = (now.hour, now.minute)
    if (9, 0) <= hm < (9, 15): return "PRE-OPEN"
    if (9, 15) <= hm < (15, 30): return "OPEN"
    return "CLOSED - AFTER HOURS"


def get_ml_engine_class():
    if os.path.exists("model_config.json"):
        try:
            with open("model_config.json", encoding="utf-8") as f:
                if json.load(f).get("engine") == "lstm":
                    from lstm_engine import LSTMEngine
                    return LSTMEngine
        except Exception:
            pass
    from ml_engine import MLEngine
    return MLEngine


def _read_ohlcv(path):
    raw = pd.read_csv(path, index_col=0)
    required = ["Close", "High", "Low", "Volume"]
    missing = [c for c in required if c not in raw.columns]
    if missing:
        raise ValueError(f"missing columns: {', '.join(missing)}")
    return raw[required].apply(pd.to_numeric, errors="coerce").dropna(subset=["Close"])


def _coverage_statuses(ml, dcf, technical, smart, volume):
    return {"ml": ml, "dcf": dcf, "technical": technical, "smart_money": smart, "volume": volume}


def _signal_record(symbol, price, sig, ml, dcf, sm, vol, statuses, pos):
    dcf_applicable = bool(dcf and dcf.get("dcf_applicable"))
    dcf_state = "computed" if dcf_applicable and dcf.get("status") in {"Undervalued", "Fair Value", "Overvalued"} else "not_applicable" if dcf and dcf.get("status") == "Not Applicable" else "failed"
    return {
        "symbol": symbol, "action": sig["action"], "target": ml.get("predicted_price"),
        "dcf": dcf.get("status", "Not Applicable") if dcf else "Failed", "score": sig["strength"],
        "price": price, "strength": sig["strength"], "raw_score": sig["raw_score"], "components": sig.get("components"),
        "dcf_applicable": dcf_applicable, "dcf_state": dcf_state,
        "intrinsic_value": dcf.get("intrinsic_value") if dcf else None,
        "upside_to_dcf": ((dcf.get("intrinsic_value") / price) - 1) if dcf_applicable and dcf.get("intrinsic_value") and price > 0 else None,
        "margin_of_safety": dcf.get("margin_of_safety") if dcf else None,
        "ml_dir": ml.get("direction", "HOLD"), "ml_conf": ml.get("confidence", 0), "ml_status": statuses["ml"],
        "rsi": ml.get("rsi"), "sm": sm, "volume": vol.get("volume"), "rvol": vol.get("rvol"), "vol_status": vol.get("status", "Unavailable"),
        "exit_rule": "TRAIL" if (sig["action"] == "BUY" and dcf.get("status") == "Undervalued") or (sig["action"] == "SELL" and dcf.get("status") == "Overvalued") else "FIXED 5D/2.5R",
        "entry_type": None, "entry_price": None, "exit_level": pos.get("take_profit"), "stop_loss": pos.get("stop_loss"),
        "risk_distance": pos.get("risk_distance"), "trailing_stop_activation": pos.get("trailing_stop_activation"), "trailing_stop": pos.get("trailing_stop"), "take_profit": pos.get("take_profit"),
        "funded": False, "funded_note": None, "unfunded_reason": None, "qty": 0, "allocation": 0,
        "rank": None, "analysis_status": statuses, "coverage": sum(v == "Available" for v in statuses.values()), "partial": any(v not in ("Available", "Not Applicable") for v in statuses.values()), "reason": sig["reason"], "position": pos,
    }


def _stock_summary(symbol, action="HOLD", status="Insufficient Data", reason=None, price=None, analysis_status=None):
    return {"symbol": symbol, "action": action, "status": status, "status_reason": reason, "price": price, "analysis_status": analysis_status or {}, "coverage": sum(v == "Available" for v in (analysis_status or {}).values()), "partial": any(v not in ("Available", "Not Applicable") for v in (analysis_status or {}).values())}


def main():
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    MLEngineClass = get_ml_engine_class()
    terminal = BloombergTerminal()
    risk_mgr = RiskManager(TOTAL_CAPITAL)
    decision_engine = DecisionEngine()
    smart_money = SmartMoneyEngine()
    volume_engine = VolumeEngine()
    data_dir = "data/ohlcv"
    if not os.path.isdir(data_dir):
        print("Error: data/ohlcv is missing. Run python import_data.py first.")
        return
    nifty_path = os.path.join(data_dir, "^NSEI.csv")
    if not os.path.exists(nifty_path):
        print("Error: Nifty 50 index data is missing.")
        return
    nifty_df = _read_ohlcv(nifty_path)[["Close"]]
    vix_path = os.path.join(data_dir, "^INDIAVIX.csv")
    vix_df = pd.read_csv(vix_path, index_col=0)[["Close"]] if os.path.exists(vix_path) else None
    data_symbols = {f[:-4] for f in os.listdir(data_dir) if f.endswith(".csv") and not f.startswith("^")}
    universe_symbols = set(data_symbols)
    try:
        universe = pd.read_csv("all_stocks.csv", dtype=str)
        if "yf_ticker" in universe.columns:
            universe_symbols.update(
                str(value).strip()
                for value in universe["yf_ticker"].dropna()
                if str(value).strip() and str(value).strip().lower() != "nan"
            )
    except Exception:
        pass
    symbols = sorted(universe_symbols)

    # Breadth is calculated once from the eligible universe, before any stock is processed.
    breadth_values = []
    for symbol in symbols:
        try:
            if not os.path.exists(os.path.join(data_dir, f"{symbol}.csv")):
                continue
            df = _read_ohlcv(os.path.join(data_dir, f"{symbol}.csv"))
            if len(df) >= MIN_PRICE_ROWS:
                sma = df["Close"].rolling(MIN_PRICE_ROWS).mean().iloc[-1]
                if np.isfinite(sma): breadth_values.append(float(df["Close"].iloc[-1] > sma))
        except Exception:
            continue
    breadth = round(float(np.mean(breadth_values) * 100), 2) if breadth_values else None
    regime = MarketRegime.get_regime(nifty_df, vix_df, breadth)

    dcf_cache = {}
    fund_dir = "data/fundamentals"
    for symbol in symbols:
        path = os.path.join(fund_dir, f"{symbol}_info.json")
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f: dcf_cache[symbol] = json.load(f)
            except Exception: pass

    scan_stats = Counter(discovered=len(symbols), excluded=0)
    all_stocks, signals, candidates, indicators, volume_pulse, positions, last_dates = [], [], [], [], [], [], []
    start = time.time(); print(f"Scanning {len(symbols)} stocks...")
    for index, symbol in enumerate(symbols, 1):
        statuses = _coverage_statuses("Not Calculated", "Not Calculated", "Not Calculated", "Not Calculated", "Not Calculated")
        path = os.path.join(data_dir, f"{symbol}.csv")
        try:
            df = _read_ohlcv(path)
        except Exception as exc:
            scan_stats["failed"] += 1
            all_stocks.append(_stock_summary(symbol, status="Failed", reason=str(exc), analysis_status=statuses))
            continue
        if len(df) < MIN_PRICE_ROWS:
            scan_stats["insufficient_data"] += 1
            all_stocks.append(_stock_summary(symbol, status="Insufficient Data", reason=f"{len(df)} rows; need at least {MIN_PRICE_ROWS}", price=float(df.Close.iloc[-1]) if not df.empty else None, analysis_status=statuses))
            continue
        price = float(df.Close.iloc[-1]); last_dates.append(str(df.index[-1])[:10])
        ml = {"predicted_price": 0, "direction": "HOLD", "confidence": 0, "rsi": 50}
        try:
            if len(df) < MIN_ML_ROWS:
                statuses["ml"] = "Insufficient Data"
            else:
                engine = MLEngineClass()
                if not engine.load(symbol):
                    if not engine.train(df):
                        statuses["ml"] = "Failed"
                    else:
                        engine.save(symbol); statuses["ml"] = "Available"
                else:
                    statuses["ml"] = "Available"
                if statuses["ml"] == "Available": ml = engine.predict(df)
        except Exception:
            statuses["ml"] = "Failed"
        try:
            sm = smart_money.analyze(df); statuses["smart_money"] = "Available"
        except Exception:
            sm = "Neutral"; statuses["smart_money"] = "Failed"
        try:
            vol = volume_engine.analyze(df); statuses["volume"] = "Available"
        except Exception:
            vol = {"volume": None, "rvol": None, "status": "Unavailable", "price_up": None, "volume_score": 0}; statuses["volume"] = "Failed"
        try:
            tech_rsi = ml.get("rsi", 50); statuses["technical"] = "Available"
        except Exception:
            tech_rsi = 50; statuses["technical"] = "Failed"
        try:
            dcf = run_dcf_from_local(symbol, price, info_override=dcf_cache.get(symbol), vix=regime.get("vix"))
            statuses["dcf"] = "Not Applicable" if dcf.get("status") == "Not Applicable" else "Available" if dcf.get("dcf_applicable") else "Failed"
        except Exception:
            dcf = {"status": "Failed", "dcf_applicable": False}; statuses["dcf"] = "Failed"
        market_for_signal = dict(regime)
        sig = decision_engine.generate_signal(ml, dcf, market_for_signal, sm, volume_output=vol)
        atr = pd.concat([df.High-df.Low, (df.High-df.Close.shift()).abs(), (df.Low-df.Close.shift()).abs()], axis=1).max(axis=1).rolling(14).mean().iloc[-1]
        pos = risk_mgr.calculate_position(price, sig["strength"], df, action=sig["action"], is_trending=regime.get("trend") == "TRENDING", pre_calculated_atr=atr)
        record = _signal_record(symbol, price, sig, ml, dcf, sm, vol, statuses, pos)
        signals.append(record)
        all_stocks.append({"symbol": symbol, "action": sig["action"], "status": "Partially Processed" if record["partial"] else "Successfully Processed", "status_reason": None, "price": price, "analysis_status": statuses, "coverage": record["coverage"], "partial": record["partial"], "signal": sig["action"], "strength": sig["strength"], "dcf_status": record["dcf"], "ml_status": statuses["ml"]})
        scan_stats["processed"] += 1; scan_stats["partial"] += int(record["partial"])
        indicators.append({"symbol": symbol, "rsi": ml.get("rsi"), "dir": ml.get("direction"), "conf": ml.get("confidence"), "sm": sm})
        volume_pulse.append({"symbol": symbol, **vol})
        if sig["action"] in ("BUY", "SELL"):
            candidates.append({"symbol": symbol, "action": sig["action"], "strength": sig["strength"], "current_price": price, "pos": pos, "timing": sig["timing"], "record": record})
        if index % 25 == 0 or index == len(symbols): print(f"  {index}/{len(symbols)}")

    # Funding is deliberately separate from recommendation ranking. SELL signals remain hypothetical.
    candidates.sort(key=lambda c: (c["strength"], abs(c["record"]["raw_score"])), reverse=True)
    remaining = float(TOTAL_CAPITAL); funded = {}; total_deployed = 0.0
    for cand in candidates:
        rec = cand["record"]
        if cand["action"] == "SELL":
            rec["unfunded_reason"] = "Hypothetical short signal; no short position funded"
            continue
        qty = min(cand["pos"]["quantity"], int(remaining // cand["current_price"]))
        if qty <= 0:
            rec["unfunded_reason"] = "Insufficient available capital for one share"
            continue
        alloc = round(qty * cand["current_price"], 2); remaining -= alloc; total_deployed += alloc
        rec.update({"funded": True, "qty": qty, "allocation": alloc, "entry_type": "MARKET", "entry_price": round(cand["current_price"], 2), "stop_loss": cand["pos"]["stop_loss"], "trailing_stop_activation": cand["pos"]["trailing_stop_activation"], "trailing_stop": cand["pos"]["trailing_stop"], "take_profit": cand["pos"]["take_profit"], "exit_level": cand["pos"]["take_profit"]})
        funded[cand["symbol"]] = rec
        positions.append({"symbol": cand["symbol"], "qty": qty, "alloc": alloc, "cmp": cand["current_price"], "entry": cand["current_price"], "type": "LONG", "entry_type": "MARKET", "entry_price": cand["current_price"], "exit_rule": rec["exit_rule"], "exit_level": rec["exit_level"], "stop_loss": rec["stop_loss"], "trailing_stop_activation": rec["trailing_stop_activation"], "trailing_stop": rec["trailing_stop"], "take_profit": rec["take_profit"], "strength": rec["strength"]})
    for rank, rec in enumerate(sorted(signals, key=lambda x: (x["strength"], abs(x["raw_score"])), reverse=True), 1):
        rec["rank"] = rank
        if rec["symbol"] in funded: rec.update({"funded": True, "qty": funded[rec["symbol"]]["qty"], "allocation": funded[rec["symbol"]]["allocation"]})
    for rec in signals:
        if rec["action"] in ("BUY", "SELL") and not rec["funded"] and not rec["unfunded_reason"]: rec["unfunded_reason"] = "Recommendation not funded; funding is separate from conviction"

    dcf_under = [s for s in signals if s["dcf"] == "Undervalued"]
    dcf_fair = [s for s in signals if s["dcf"] in ("Fair Value", "Not Applicable", "Failed")]
    dcf_over = [s for s in signals if s["dcf"] == "Overvalued"]
    recommendations = sorted(signals, key=lambda x: (x["strength"], abs(x["raw_score"])), reverse=True)[:10]
    holidays = load_market_holidays(); now = datetime.now(IST); as_of = Counter(last_dates).most_common(1)[0][0] if last_dates else None
    previous = now.date() - timedelta(days=1); holiday_set = set(holidays)
    while previous.weekday() >= 5 or previous.strftime("%Y-%m-%d") in holiday_set: previous -= timedelta(days=1)
    dashboard_data = {
        "tags": [(market_status(now, holidays), terminal.c["s"]), (regime["volatility"], terminal.c["w"]), (regime["trend"], terminal.c["w"])],
        "vix": regime["vix"], "breadth": regime["breadth"], "capital": TOTAL_CAPITAL, "long_deployed": round(total_deployed,2), "short_deployed": 0.0, "deployed": round(total_deployed,2), "remaining": round(remaining,2),
        "undervalued_signals": dcf_under, "fair_value_signals": dcf_fair, "overvalued_signals": dcf_over, "indicators": indicators, "volume_pulse": volume_pulse, "positions": positions, "short_positions": [],
        "edge_score": round(recommendations[0]["strength"]*100, 1) if recommendations else 0, "max_risk": risk_mgr.max_risk_pct, "recs": recommendations, "scan_seconds": round(time.time()-start,2), "universe_size": len(symbols), "scanned_count": len(signals), "engine_used": MLEngineClass.__name__,
        "dcf_computed": sum(s["dcf_state"] == "computed" for s in signals), "dcf_not_applicable": sum(s["dcf_state"] == "not_applicable" for s in signals), "fundamentals_available": len(dcf_cache), "funded_count": len(positions), "unfunded_count": sum(s["action"] in ("BUY","SELL") and not s["funded"] for s in signals), "market_state": market_status(now, holidays), "holidays": holidays, "data_as_of": as_of, "is_stale": bool(as_of and as_of < previous.strftime("%Y-%m-%d")),
        "all_stocks": all_stocks, "scan_stats": dict(scan_stats), "coverage": {"total": len(signals), "ml": sum(s["analysis_status"]["ml"] == "Available" for s in signals), "dcf": sum(s["analysis_status"]["dcf"] == "Available" for s in signals), "technical": sum(s["analysis_status"]["technical"] == "Available" for s in signals), "partial": scan_stats["partial"]},
    }
    print(f"Scan summary: discovered={scan_stats['discovered']} processed={scan_stats['processed']} partial={scan_stats['partial']} insufficient={scan_stats['insufficient_data']} failed={scan_stats['failed']}")
    terminal.render(dashboard_data)
    try:
        from web_export import export_dashboard
        export_dashboard(dashboard_data, candidates, out_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "data"))
    except Exception as exc:
        print(f"Warning: dashboard export failed: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
