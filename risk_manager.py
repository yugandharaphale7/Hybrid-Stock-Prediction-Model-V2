import numpy as np
import pandas as pd


class MarketRegime:
    @staticmethod
    def get_regime(nifty_df, vix_df, pre_calculated_breadth):
        vix_val = None
        if vix_df is not None and not vix_df.empty and "Close" in vix_df:
            values = pd.to_numeric(vix_df["Close"], errors="coerce").dropna()
            if not values.empty:
                vix_val = float(values.iloc[-1])
        volatility = "UNAVAILABLE" if vix_val is None else "HIGH VOL" if vix_val > 18 else "LOW VOL"
        close = pd.to_numeric(nifty_df["Close"], errors="coerce").dropna()
        sma_50 = close.rolling(50).mean().iloc[-1] if len(close) >= 50 else np.nan
        sma_200 = close.rolling(200).mean().iloc[-1] if len(close) >= 200 else np.nan
        trend = "UNAVAILABLE" if not np.isfinite(sma_50) or not np.isfinite(sma_200) else "TRENDING" if sma_50 > sma_200 else "RANGING"
        return {"volatility": volatility, "trend": trend, "vix": vix_val, "breadth": pre_calculated_breadth}


class RiskManager:
    def __init__(self, total_capital):
        self.total_capital = total_capital
        self.max_risk_pct = 2.0

    def calculate_position(self, current_price, signal_strength, df_ohlcv, action="BUY", is_trending=False, available_capital=None, pre_calculated_atr=None):
        if not np.isfinite(current_price) or current_price <= 0 or action not in ("BUY", "SELL"):
            return {"quantity": 0, "allocation": 0, "stop_loss": None, "trailing_stop_activation": None, "trailing_stop": None, "take_profit": None, "risk_distance": None}
        available_capital = self.total_capital if available_capital is None else available_capital
        if pre_calculated_atr is None:
            high, low, close = df_ohlcv["High"], df_ohlcv["Low"], df_ohlcv["Close"]
            tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
            atr_values = tr.rolling(14).mean().dropna()
            atr = float(atr_values.iloc[-1]) if not atr_values.empty else current_price * 0.02
        else:
            atr = float(pre_calculated_atr)
        if not np.isfinite(atr) or atr <= 0:
            atr = current_price * 0.02
        distance = max(atr * 1.5, current_price * 0.02)
        stop_loss = current_price - distance if action == "BUY" else current_price + distance
        trailing_stop_activation = current_price + distance if action == "BUY" else current_price - distance
        take_profit = current_price + distance * 2.5 if action == "BUY" else current_price - distance * 2.5
        raw_qty = int((self.total_capital * self.max_risk_pct / 100) / distance)
        qty = max(1, int(raw_qty * max(0.0, signal_strength))) if raw_qty > 0 else 0
        cap_pct = 0.15 if is_trending and signal_strength >= 0.6 else 0.10 if is_trending and signal_strength >= 0.4 else 0.05
        qty = min(qty, int(self.total_capital * cap_pct / current_price), int(max(0, available_capital) / current_price))
        return {
            "quantity": max(0, qty),
            "allocation": max(0, qty) * current_price,
            "risk_distance": round(distance, 2),
            "stop_loss": round(stop_loss, 2),
            "trailing_stop_activation": round(trailing_stop_activation, 2),
            "trailing_stop": None,
            "take_profit": round(take_profit, 2),
        }
