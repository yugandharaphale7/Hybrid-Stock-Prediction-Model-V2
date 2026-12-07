import pandas as pd
import numpy as np
import os
from dcf_engine import run_dcf_from_local
from decision_engine import DecisionEngine
from smart_money_engine import SmartMoneyEngine

class ForwardPredictor:
    def __init__(self):
        # Use the exact same engines as main.py for perfect sync
        self.decision_engine = DecisionEngine()
        self.sm_engine = SmartMoneyEngine()

    def _calculate_indicators(self, df):
        close = df['Close']; volume = df['Volume']; high = df['High']; low = df['Low']
        sma_20 = close.rolling(window=20).mean()
        sma_50 = close.rolling(window=50).mean()
        sma_200 = close.rolling(window=200).mean()
        df['Mom_20'] = (close - sma_20) / sma_20
        delta = close.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        df['RSI'] = 100 - (100 / (1 + rs))
        df['Regime_Trending'] = sma_50 > sma_200 
        return df

    def scan_and_predict(self, symbols):
        predictions = []
        
        for symbol in symbols:
            file_path = os.path.join('data/ohlcv', f"{symbol}.csv")
            if not os.path.exists(file_path): continue
            
            try:
                df = pd.read_csv(file_path, index_col=0, parse_dates=True, date_format='%Y-%m-%d').iloc[-1250:]
                df = self._calculate_indicators(df)
                
                # Drop NaNs to prevent math errors on the last row
                df.dropna(inplace=True) 
                if df.empty: continue
                
                last_row = df.iloc[-1]
                current_price = last_row['Close']
                
                # 1. Get DCF Status
                dcf_res = run_dcf_from_local(symbol, current_price)
                dcf_status = dcf_res['status'] if dcf_res else "Fair Value"
                
                # 2. Build ML Proxy (Matches ml_engine output structure)
                ml_conf = min(abs(last_row['Mom_20']) * 15, 1.0)
                ml_dir = "UP" if last_row['Mom_20'] > 0 else "DOWN"
                ml_output = {'direction': ml_dir, 'confidence': ml_conf, 'rsi': last_row['RSI']}
                
                # 3. Build DCF Dict
                dcf_output = {'status': dcf_status}
                
                # 4. Build Market Regime Proxy
                market_regime = {
                    'trend': "TRENDING" if last_row['Regime_Trending'] else "RANGING",
                    'volatility': "LOW VOL", 
                    'breadth': 55.0 
                }
                
                # 5. Get Real Smart Money Output
                sm_output = self.sm_engine.analyze(df)
                
                # RUN THROUGH OFFICIAL ENGINE
                sig = self.decision_engine.generate_signal(ml_output, dcf_output, market_regime, sm_output)
                score = sig.get('raw_score', 0)
                
                # 5-DAY EXTRAPOLATION MATH
                if sig['action'] == "BUY": 
                    move_multiplier = (score - 30) / 100 
                    predicted_price = round(current_price + (current_price * move_multiplier * 0.02), 2)
                    action = "BUY"
                elif sig['action'] == "SELL": 
                    move_multiplier = (-score - 30) / 100
                    predicted_price = round(current_price - (current_price * move_multiplier * 0.02), 2)
                    action = "SELL"
                else:
                    predicted_price = round(current_price, 2)
                    action = "HOLD"
                    
                predictions.append({
                    'symbol': symbol, 
                    'current': current_price, 
                    'predicted': predicted_price,
                    'action': action, 
                    'score': score, 
                    'dcf_status': dcf_status
                })
            except Exception:
                pass # Silent skip to keep terminal clean

        return predictions


def safe_float(val):
    if pd.isna(val) or val is None: return "     N/A"
    try: return f"{float(val):>9.2f}"
    except: return "     N/A"


def main():
    print("Generating 5-Day Forward Predictions...")
    print("="*90)
    
    constituents_path = 'all_stocks.csv'
    if not os.path.exists(constituents_path):
        print("Error: all_stocks.csv not found."); return
        
    symbols = pd.read_csv(constituents_path)['yf_ticker'].dropna().unique().tolist()
    
    predictor = ForwardPredictor()
    all_predictions = predictor.scan_and_predict(symbols)
    
    # Sort by strongest absolute edge
    all_predictions.sort(key=lambda x: abs(x['score']), reverse=True)
    
    # Optional: Limit to top 15 to keep the terminal clean
    top_predictions = all_predictions[:15]

    # PRINT PREDICTIONS
    print(f"{'Symbol':<10} | {'Current':>10} | {'5-Day Pred':<10} | {'Action':<6} | {'Edge':<5} | {'Logic'}")
    print("-"*90)
    
    for f in top_predictions:
        edge = round(abs(f['score']), 0)
        if f['action'] == 'BUY': logic = "Value/Momentum Bullish"
        elif f['action'] == 'SELL': logic = "Overvalued/Distribution"
        else: logic = "No Clear Edge"
            
        print(f"{f['symbol']:<10} | {safe_float(f['current'])} | {safe_float(f['predicted'])} | {f['action']:<6} | {edge:<5} | {logic}")
        
    print("="*90)

if __name__ == "__main__":
    main()