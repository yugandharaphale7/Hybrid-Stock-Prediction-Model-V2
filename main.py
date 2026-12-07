import pandas as pd
import numpy as np
import os
import json
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def load_market_holidays(path="market_holidays.json"):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        if isinstance(raw, dict):
            return [str(x).strip() for x in raw.get("holidays", []) if str(x).strip()]
    except Exception:
        pass
    return []


def market_status(now=None, holidays=None):
    if holidays is None:
        holidays = load_market_holidays()
    holiday_set = set(holidays)
    if now is None:
        now = datetime.now(IST)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    else:
        now = now.astimezone(IST)

    if now.strftime("%Y-%m-%d") in holiday_set:
        return "CLOSED - HOLIDAY"
    if now.weekday() >= 5:
        return "CLOSED - WEEKEND"
    hm = (now.hour, now.minute)
    if (9, 0) <= hm < (9, 15):
        return "PRE-OPEN"
    if (9, 15) <= hm < (15, 30):
        return "OPEN"
    return "CLOSED - AFTER HOURS"
from dcf_engine import run_dcf_from_local
from risk_manager import MarketRegime, RiskManager
from decision_engine import DecisionEngine
from dashboard import BloombergTerminal
from smart_money_engine import SmartMoneyEngine
from volume_engine import VolumeEngine

TOTAL_CAPITAL = 100000

def get_ml_engine_class():
    config_path = 'model_config.json'
    engine_choice = 'ml'
    if os.path.exists(config_path):
        try:
            with open(config_path, 'r') as f:
                config = json.load(f)
            engine_choice = config.get('engine', 'ml')
        except Exception:
            pass

    if engine_choice == 'lstm':
        from lstm_engine import LSTMEngine
        print("Using LSTM (Deep Learning) engine [SLOW MODE]")
        return LSTMEngine
    else:
        from ml_engine import MLEngine
        print("Using Random Forest engine [FAST MODE]")
        return MLEngine

def main():
    MLEngineClass = get_ml_engine_class()
    terminal = BloombergTerminal()
    risk_mgr = RiskManager(total_capital=TOTAL_CAPITAL)
    decision_engine = DecisionEngine()
    smart_money_engine = SmartMoneyEngine()
    volume_engine = VolumeEngine()
    
    os.makedirs('models', exist_ok=True)
    
    data_dir = 'data/ohlcv'
    if not os.path.exists(data_dir):
        print("Error: 'data/ohlcv' folder not found. Please run import_data.py first.")
        return

    nifty_path = os.path.join(data_dir, "^NSEI.csv")
    vix_path = os.path.join(data_dir, "^INDIAVIX.csv")
    
    if not os.path.exists(nifty_path):
        print("Error: Nifty 50 index data missing.")
        return
        
    nifty_df = pd.read_csv(nifty_path, index_col=0)[['Close']].astype(float)
    vix_df = pd.read_csv(vix_path, index_col=0)[['Close']].astype(float) if os.path.exists(vix_path) else None
    
    symbols = [f.replace('.csv', '') for f in os.listdir(data_dir) if f.endswith('.csv') and not f.startswith('^')]
    
    # Pre-load DCF
    dcf_cache = {}
    fund_dir = 'data/fundamentals'
    if os.path.exists(fund_dir):
        for sym in symbols:
            info_path = os.path.join(fund_dir, f"{sym}_info.json")
            if os.path.exists(info_path):
                try:
                    with open(info_path, 'r') as f:
                        dcf_cache[sym] = json.load(f)
                except Exception:
                    pass
    
    base_regime = MarketRegime.get_regime(nifty_df, vix_df, 50.0)
    
    signals = []
    indicators = []
    volume_pulse = []
    positions = []
    short_positions = []
    candidates = []
    all_recs = []
    total_deployed = 0
    total_short_deployed = 0
    breadth_data = []
    last_dates = []

    print("Initializing scan...", end="", flush=True)
    start_time = time.time()

    # SPEED OPTIMIZATION 1: Print less frequently (every 50 stocks) to save terminal I/O time
    PRINT_INTERVAL = 50 

    for i, symbol in enumerate(symbols):
        file_path = os.path.join(data_dir, f"{symbol}.csv")
        try:
            # Read Data
            df = pd.read_csv(file_path, index_col=0)[['Close', 'High', 'Low', 'Volume']].astype(float)
        except Exception:
            continue
            
        if len(df) >= 50:
            is_bullish = 1 if df['Close'].iloc[-1] > df['Close'].rolling(50).mean().iloc[-1] else 0
            breadth_data.append(is_bullish)
            
        if len(df) < 500: continue 
        
        try:
            current_price = float(df['Close'].iloc[-1])
            if current_price <= 0: continue
            
            live_breadth = (sum(breadth_data) / len(breadth_data) * 100) if breadth_data else 50
            regime = base_regime.copy()
            regime['breadth'] = live_breadth
            
            # --- ML ENGINE ---
            ml = MLEngineClass()
            status_msg = "LOAD" # Assume load first
            
            if not ml.load(symbol):
                status_msg = "TRAIN"
                if not ml.train(df): continue
                ml.save(symbol)
            else:
                status_msg = "LOAD"
            
            ml_res = ml.predict(df)
            
            # --- OTHER ANALYSIS ---
            sm_res = smart_money_engine.analyze(df)
            vol_res = volume_engine.analyze(df)
            dcf_res = run_dcf_from_local(symbol, current_price, info_override=dcf_cache.get(symbol), vix=regime['vix'])
            sig = decision_engine.generate_signal(ml_res, dcf_res, regime, sm_res, volume_output=vol_res)
            dcf_status = dcf_res['status'] if dcf_res else 'N/A'
            
            # SPEED OPTIMIZATION 2: Calculate ATR once here instead of inside risk_manager
            # This saves a full rolling window calculation per stock
            high = df['High']; low = df['Low']; close = df['Close']
            tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
            atr_val = tr.rolling(14).mean().dropna().iloc[-1] if len(tr) > 14 else current_price * 0.02
            
            # Calculate Position (Passing pre-calculated ATR) - Pass 1: unconstrained sizing
            is_trending = regime['trend'] == "TRENDING"
            if sig['action'] in ('BUY', 'SELL'):
                pos = risk_mgr.calculate_position(current_price, sig['strength'], df, action=sig['action'], is_trending=is_trending, available_capital=TOTAL_CAPITAL, pre_calculated_atr=atr_val)
            
            if (sig['action'] == 'BUY' and dcf_status == 'Undervalued') or (sig['action'] == 'SELL' and dcf_status == 'Overvalued'):
                sig_exit_rule = "TRAIL"
            else:
                sig_exit_rule = "FIXED 5D/2.5R"

            valid_closes = df['Close'].dropna()
            if not valid_closes.empty:
                last_dates.append(str(valid_closes.index[-1])[:10])
            if not np.isnan(current_price):
                signal_price = current_price
            else:
                signal_price = float(valid_closes.iloc[-1]) if not valid_closes.empty else 0.0

            dcf_applicable = bool(dcf_res and dcf_res.get('dcf_applicable', False))
            if not dcf_applicable:
                dcf_state = 'not_applicable'
            elif dcf_res.get('dcf_note') == 'non-positive equity value':
                dcf_state = 'negative_equity'
            else:
                dcf_state = 'computed'

            intrinsic_val = None
            upside_to_dcf = None
            if dcf_state == 'computed' and dcf_res.get('intrinsic_value') is not None:
                iv = float(dcf_res['intrinsic_value'])
                if np.isfinite(iv):
                    intrinsic_val = iv
                    if signal_price > 0:
                        upside_to_dcf = round(max(-1.0, (iv / signal_price) - 1.0), 4)

            hypo_entry_type = None
            hypo_entry_price = None
            hypo_exit_level = None
            hypo_stop_loss = None
            if sig['action'] == 'BUY' and pos.get('stop_loss', 0) > 0:
                hypo_stop_loss = pos['stop_loss']
                if "DIP" in sig['timing']:
                    hypo_entry_type = "LIMIT"
                    hypo_entry_price = round(signal_price - ((signal_price - hypo_stop_loss) / 2), 2)
                else:
                    hypo_entry_type = "MARKET"
                    hypo_entry_price = round(signal_price, 2)
                if dcf_status == 'Undervalued':
                    hypo_exit_level = round(signal_price + (signal_price - hypo_stop_loss), 2)
                else:
                    hypo_exit_level = pos.get('take_profit')
            elif sig['action'] == 'SELL' and pos.get('stop_loss', 0) > 0:
                hypo_stop_loss = pos['stop_loss']
                if "BOUNCE" in sig['timing']:
                    hypo_entry_type = "LIMIT"
                    hypo_entry_price = round(signal_price + ((hypo_stop_loss - signal_price) / 2), 2)
                else:
                    hypo_entry_type = "MARKET"
                    hypo_entry_price = round(signal_price, 2)
                if dcf_status == 'Overvalued':
                    hypo_exit_level = round(signal_price - (hypo_stop_loss - signal_price), 2)
                else:
                    hypo_exit_level = pos.get('take_profit')

            signals.append({
                'symbol': symbol,
                'action': sig['action'],
                'target': ml_res['predicted_price'],
                'dcf': dcf_status,
                'score': sig['strength'],
                'price': signal_price,
                'strength': sig['strength'],
                'raw_score': sig['raw_score'],
                'components': sig.get('components'),
                'dcf_applicable': dcf_applicable,
                'dcf_state': dcf_state,
                'intrinsic_value': intrinsic_val,
                'upside_to_dcf': upside_to_dcf,
                'margin_of_safety': dcf_res.get('margin_of_safety') if dcf_res else None,
                'ml_dir': ml_res['direction'],
                'ml_conf': ml_res['confidence'],
                'rsi': ml_res.get('rsi'),
                'sm': sm_res,
                'rvol': vol_res['rvol'],
                'vol_status': vol_res['status'],
                'exit_rule': sig_exit_rule,
                'entry_type': hypo_entry_type,
                'entry_price': hypo_entry_price,
                'exit_level': hypo_exit_level,
                'stop_loss': hypo_stop_loss,
                'funded': False,
                'funded_note': None,
                'unfunded_reason': None,
                'qty': 0,
                'allocation': 0,
                'rank': None,
            })
            indicators.append({
                'symbol': symbol, 'rsi': ml_res['rsi'], 
                'dir': ml_res['direction'], 'conf': ml_res['confidence'],
                'sm': sm_res
            })
            volume_pulse.append({
                'symbol': symbol, 'rvol': vol_res['rvol'],
                'status': vol_res['status'], 'price_up': vol_res['price_up']
            })
            
            if sig['action'] in ('BUY', 'SELL'):
                cap_pct = 0.15 if (is_trending and sig['strength'] >= 0.6) else (0.10 if (is_trending and sig['strength'] >= 0.4) else 0.05)
                pos_cap = int(TOTAL_CAPITAL * cap_pct)
                candidates.append({
                    'symbol': symbol,
                    'action': sig['action'],
                    'strength': sig['strength'],
                    'raw_score': sig['raw_score'],
                    'components': sig.get('components'),
                    'current_price': current_price,
                    'signal_price': signal_price,
                    'pos_cap': pos_cap,
                    'timing': sig['timing'],
                    'reason': sig['reason'],
                    'dcf_status': dcf_status,
                    'dcf_applicable': dcf_applicable,
                    'dcf_state': dcf_state,
                    'intrinsic_value': intrinsic_val,
                    'upside_to_dcf': upside_to_dcf,
                    'margin_of_safety': dcf_res.get('margin_of_safety') if dcf_res else None,
                    'pos': pos,
                })
            
            # PRINT LOGIC: Only print every 50 stocks or on the last one
            if (i + 1) % PRINT_INTERVAL == 0 or (i + 1) == len(symbols):
                print(f"\r[{i+1}/{len(symbols)}] Scanning... ({status_msg})", end="", flush=True)
            
        except Exception:
            continue 

    elapsed_time = time.time() - start_time
    print(f"\rScan completed in {elapsed_time:.2f} seconds.                ") 

    # Pass 2: Allocate capital to strongest signals first
    candidates.sort(key=lambda c: (c['strength'], abs(c['raw_score'])), reverse=True)
    remaining = TOTAL_CAPITAL
    funded_map = {}
    unfunded_reason_map = {}

    for cand_rank, cand in enumerate(candidates, start=1):
        pos = cand['pos']
        current_price = cand['current_price']
        sym_key = cand['symbol']
        if pos['quantity'] <= 0 or np.isnan(current_price) or current_price <= 0:
            sp = cand.get('signal_price', 0)
            pc = cand.get('pos_cap', int(TOTAL_CAPITAL * 0.05))
            unfunded_reason_map[sym_key] = (
                f"1 share (Rs {sp:,.0f}) exceeds position cap (Rs {pc:,})"
                if sp > 0 else "below risk sizing threshold"
            )
            continue
        qty = min(pos['quantity'], int(remaining // current_price))
        if qty <= 0:
            unfunded_reason_map[sym_key] = f"remaining Rs {remaining:,.0f} < 1 share (Rs {current_price:,.0f})"
            continue
        allocation = qty * current_price
        if allocation > remaining:
            qty -= 1
            if qty <= 0:
                unfunded_reason_map[sym_key] = f"remaining Rs {remaining:,.0f} < 1 share (Rs {current_price:,.0f})"
                continue
            allocation = qty * current_price
        remaining -= allocation

        funded_note = f"partial: qty {qty} of {pos['quantity']}" if qty < pos['quantity'] else None

        symbol = cand['symbol']
        action = cand['action']
        timing = cand['timing']
        dcf_status = cand['dcf_status']
        reason = cand['reason']
        strength = cand['strength']
        funded_map[symbol] = (qty, allocation, funded_note)

        alloc_exact = round(allocation, 2)
        if action == 'BUY':
            total_deployed += alloc_exact

            if "DIP" in timing:
                entry_type = "LIMIT"
                entry_price = round(current_price - ((current_price - pos['stop_loss']) / 2), 2)
                trigger_str = f"LIMIT BUY @ ₹{entry_price}"
            else:
                entry_type = "MARKET"
                entry_price = round(current_price, 2)
                trigger_str = f"MARKET BUY @ ₹{current_price:.2f}"

            if dcf_status == 'Undervalued':
                exit_rule = "TRAIL"
                atr_distance = current_price - pos['stop_loss']
                trail_activation_price = round(current_price + atr_distance, 2)
                exit_level = trail_activation_price
                trigger_str += f" | TRAIL SL > ₹{trail_activation_price}"
                exit_tp = None
            else:
                exit_rule = "FIXED 5D/2.5R"
                exit_level = pos['take_profit']
                trigger_str += f" | FIXED TP (5D/2.5R) @ ₹{pos['take_profit']}"
                exit_tp = pos['take_profit']

            positions.append({
                'symbol': symbol, 'qty': qty, 'alloc': alloc_exact,
                'cmp': current_price,
                'entry': current_price, 'type': 'LONG',
                'entry_type': entry_type, 'entry_price': entry_price,
                'exit_rule': exit_rule, 'exit_level': exit_level,
                'stop_loss': pos['stop_loss'], 'strength': strength,
            })

            all_recs.append({
                'action': action, 'qty': qty, 'symbol': symbol,
                'cmp': current_price,
                'price': current_price, 'sl': pos['stop_loss'], 'tp': exit_tp,
                'trigger': trigger_str, 'reason': reason, 'score': strength,
                'entry_type': entry_type, 'entry_price': entry_price,
                'exit_rule': exit_rule, 'exit_level': exit_level,
                'stop_loss': pos['stop_loss'], 'strength': strength,
                'components': cand.get('components'),
                'dcf_status': dcf_status,
                'dcf_applicable': cand.get('dcf_applicable', False),
                'intrinsic_value': cand.get('intrinsic_value'),
                'upside_to_dcf': cand.get('upside_to_dcf'),
                'margin_of_safety': cand.get('margin_of_safety'),
            })
        elif action == 'SELL':
            total_short_deployed += alloc_exact

            if "BOUNCE" in timing:
                entry_type = "LIMIT"
                entry_price = round(current_price + ((pos['stop_loss'] - current_price) / 2), 2)
                trigger_str = f"LIMIT SELL @ ₹{entry_price}"
            else:
                entry_type = "MARKET"
                entry_price = round(current_price, 2)
                trigger_str = f"MARKET SELL @ ₹{current_price:.2f}"

            if dcf_status == 'Overvalued':
                exit_rule = "TRAIL"
                atr_distance = pos['stop_loss'] - current_price
                trail_activation_price = round(current_price - atr_distance, 2)
                exit_level = trail_activation_price
                trigger_str += f" | TRAIL SL < ₹{trail_activation_price}"
                exit_tp = None
            else:
                exit_rule = "FIXED 5D/2.5R"
                exit_level = pos['take_profit']
                trigger_str += f" | FIXED TP (5D/2.5R) @ ₹{pos['take_profit']}"
                exit_tp = pos['take_profit']

            short_positions.append({
                'symbol': symbol, 'qty': qty, 'alloc': alloc_exact,
                'cmp': current_price,
                'entry': current_price, 'type': 'SHORT',
                'entry_type': entry_type, 'entry_price': entry_price,
                'exit_rule': exit_rule, 'exit_level': exit_level,
                'stop_loss': pos['stop_loss'], 'strength': strength,
            })

            all_recs.append({
                'action': action, 'qty': qty, 'symbol': symbol,
                'cmp': current_price,
                'price': current_price, 'sl': pos['stop_loss'], 'tp': exit_tp,
                'trigger': trigger_str, 'reason': reason, 'score': strength,
                'entry_type': entry_type, 'entry_price': entry_price,
                'exit_rule': exit_rule, 'exit_level': exit_level,
                'stop_loss': pos['stop_loss'], 'strength': strength,
                'components': cand.get('components'),
                'dcf_status': dcf_status,
                'dcf_applicable': cand.get('dcf_applicable', False),
                'intrinsic_value': cand.get('intrinsic_value'),
                'upside_to_dcf': cand.get('upside_to_dcf'),
                'margin_of_safety': cand.get('margin_of_safety'),
            })

    ranked_signals = sorted(signals, key=lambda s: (s['strength'], abs(s['raw_score'])), reverse=True)
    for rank_idx, sig_item in enumerate(ranked_signals, start=1):
        sig_item['rank'] = rank_idx
        if sig_item['symbol'] in funded_map:
            f_qty, f_alloc, f_note = funded_map[sig_item['symbol']]
            sig_item['funded'] = True
            sig_item['funded_note'] = f_note
            sig_item['unfunded_reason'] = None
            sig_item['qty'] = f_qty
            sig_item['allocation'] = round(f_alloc, 2)
        elif sig_item['symbol'] in unfunded_reason_map:
            sig_item['unfunded_reason'] = unfunded_reason_map[sig_item['symbol']]

    undervalued_signals = [s for s in signals if s['dcf'] == 'Undervalued' and s['action'] == 'BUY']
    overvalued_signals = [s for s in signals if s['dcf'] == 'Overvalued' and s['action'] == 'SELL']
    fair_value_signals = [s for s in signals if s['dcf'] == 'Fair Value' and s['action'] != 'HOLD']
    
    undervalued_signals.sort(key=lambda x: x.get('score', 0), reverse=True)
    fair_value_signals.sort(key=lambda x: x.get('score', 0), reverse=True)
    overvalued_signals.sort(key=lambda x: x.get('score', 0), reverse=True)

    holidays = load_market_holidays()
    now_ist = datetime.now(IST)
    mkt_state = market_status(now_ist, holidays)
    mkt_tag = "MARKET OPEN (EOD data)" if mkt_state == "OPEN" else mkt_state

    data_as_of = Counter(last_dates).most_common(1)[0][0] if last_dates else None
    prev_td = now_ist.date() - timedelta(days=1)
    holiday_set = set(holidays)
    while prev_td.weekday() >= 5 or prev_td.strftime("%Y-%m-%d") in holiday_set:
        prev_td -= timedelta(days=1)
    is_stale = bool(data_as_of and data_as_of < prev_td.strftime("%Y-%m-%d"))

    tags = [
        (mkt_tag, terminal.c['s'] if mkt_state == "OPEN" else terminal.c['w']),
        (regime['volatility'], terminal.c['d'] if "HIGH" in regime['volatility'] else terminal.c['g']),
        (regime['trend'], terminal.c['h'] if regime['trend']=="TRENDING" else terminal.c['w'])
    ]

    all_recs.sort(key=lambda x: x['score'], reverse=True)

    long_deployed = round(total_deployed, 2)
    short_deployed = round(total_short_deployed, 2)
    remaining_capital = round(max(0.0, TOTAL_CAPITAL - (long_deployed + short_deployed)), 2)

    dashboard_data = {
        'tags': tags,
        'vix': regime['vix'],
        'breadth': regime['breadth'],
        'capital': TOTAL_CAPITAL,
        'long_deployed': long_deployed,
        'short_deployed': short_deployed,
        'deployed': long_deployed,
        'dcf_coverage': len(dcf_cache),
        'dcf_total': len(symbols),
        'remaining': remaining_capital,
        'undervalued_signals': undervalued_signals,
        'fair_value_signals': fair_value_signals,
        'overvalued_signals': overvalued_signals,
        'indicators': indicators,
        'volume_pulse': volume_pulse,
        'positions': positions,
        'short_positions': short_positions,
        'edge_score': int(all_recs[0]['score'] * 100) if all_recs else 0,
        'diversification': min(100, (len(positions) + len(short_positions)) * 10), 
        'max_risk': risk_mgr.max_risk_pct,
        'recs': all_recs[:10],
        'scan_seconds': round(elapsed_time, 2),
        'universe_size': len(symbols),
        'scanned_count': len(indicators),
        'engine_used': MLEngineClass.__name__,
        'dcf_computed': sum(1 for s in signals if s['dcf_state'] in ('computed', 'negative_equity')),
        'dcf_not_applicable': sum(1 for s in signals if s['dcf_state'] == 'not_applicable'),
        'fundamentals_available': len(dcf_cache),
        'funded_count': len(positions) + len(short_positions),
        'unfunded_count': sum(1 for s in signals if s['action'] in ('BUY', 'SELL') and not s['funded']),
        'market_state': mkt_state,
        'holidays': holidays,
        'data_as_of': data_as_of,
        'is_stale': is_stale,
    }

    terminal.render(dashboard_data)

    try:
        from web_export import export_dashboard
        export_dashboard(dashboard_data, candidates, out_dir="web/data")
    except Exception:
        pass

if __name__ == "__main__":
    main()