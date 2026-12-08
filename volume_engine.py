import pandas as pd
import numpy as np


class VolumeEngine:
    """
    M8 -- Volume Visualization, the 4th analytical pillar.

    This is deliberately DIFFERENT from smart_money_engine.py:
    - Smart Money (OBV) looks at a SLOW, STRUCTURAL 20-day accumulation/
      distribution trend -- "has money been quietly flowing in or out
      over the last month?"
    - Volume Visualization looks at TODAY specifically -- "is today's
      volume unusual, and does it agree or disagree with today's price
      move?" This is a fast, immediate confirmation/rejection signal,
      not a duplicate of Smart Money.

    Core metric: Relative Volume (RVOL) = today's volume / 20-day average
    volume. RVOL > 1.5x is considered "High Volume" (something unusual is
    happening); RVOL < 0.5x is "Low Volume" (thin, low-conviction trading).
    """

    def __init__(self, lookback=20, high_rvol_threshold=1.5, low_rvol_threshold=0.5):
        self.lookback = lookback
        self.high_rvol_threshold = high_rvol_threshold
        self.low_rvol_threshold = low_rvol_threshold

    def analyze(self, df):
        try:
            if "Volume" not in df or "Close" not in df:
                return self._unavailable_result()
            volume = pd.to_numeric(df['Volume'], errors="coerce")
            close = pd.to_numeric(df['Close'], errors="coerce")

            if len(volume) < self.lookback + 1:
                return self._unavailable_result()

            avg_volume = volume.rolling(self.lookback).mean().iloc[-1]
            today_volume = volume.iloc[-1]

            if pd.isna(today_volume) or pd.isna(avg_volume) or avg_volume <= 0:
                return self._unavailable_result()

            rvol = float(today_volume / avg_volume)

            price_up = None
            if len(close) > 1:
                price_up = bool(close.iloc[-1] > close.iloc[-2])

            if rvol >= self.high_rvol_threshold:
                status = "High Volume"
            elif rvol <= self.low_rvol_threshold:
                status = "Low Volume"
            else:
                status = "Normal Volume"

            # Volume Confirmation Score (feeds into decision_engine.py):
            # elevated volume CONFIRMS the day's price direction (real
            # participation behind the move) or REJECTS it (heavy volume
            # against the day's direction is often a warning sign, e.g.
            # a reversal or distribution day).
            volume_score = 0
            if status == "High Volume" and price_up is True:
                volume_score = 10
            elif status == "High Volume" and price_up is False:
                volume_score = -10

            return {
                'rvol': round(rvol, 2),
                'volume': float(today_volume),
                'status': status,
                'price_up': price_up,
                'volume_score': volume_score
            }
        except Exception:
            return self._neutral_result()

    @staticmethod
    def _unavailable_result():
        return {'volume': None, 'rvol': None, 'status': 'Unavailable', 'price_up': None, 'volume_score': 0}
