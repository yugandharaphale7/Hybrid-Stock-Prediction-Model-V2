"""
Compares the existing Random Forest model (ml_engine.py) against the new
LSTM deep learning model (lstm_engine.py) using a proper train/test split
-- each model is tested ONLY on data it never trained on.

Run this once (or whenever you want to re-check):
    python model_comparison.py

It writes the winner to model_config.json, which main.py and
backtester.py read automatically to decide which engine to use.
"""
import pandas as pd
import numpy as np
import os
import json
from ml_engine import MLEngine
from lstm_engine import LSTMEngine

DATA_DIR = 'data/ohlcv'
SAMPLE_SIZE = 40          # number of stocks to test on (keeps runtime reasonable)
TEST_FRACTION = 0.2       # last 20% of each stock's history = held-out test set
CONFIG_PATH = 'model_config.json'


def _train_test_split(df, test_fraction):
    split_idx = int(len(df) * (1 - test_fraction))
    return df.iloc[:split_idx].copy(), df.iloc[split_idx:].copy()


def _evaluate_engine(engine_class, symbol_dfs):
    """Trains a fresh engine per stock on the train slice, then checks
    prediction accuracy against the held-out test slice's actual 5-day
    forward return direction."""
    correct = 0
    total = 0

    for symbol, df in symbol_dfs:
        train_df, test_df = _train_test_split(df, TEST_FRACTION)
        if len(train_df) < 600 or len(test_df) < 30:
            continue

        engine = engine_class()
        try:
            if not engine.train(train_df):
                continue
        except Exception:
            continue

        # Walk through the test slice, predicting at each point using
        # only data up to that point (train history + test history so far)
        combined = pd.concat([train_df, test_df])
        train_len = len(train_df)

        for i in range(train_len, len(combined) - 5):
            window_df = combined.iloc[:i + 1]
            try:
                pred = engine.predict(window_df)
            except Exception:
                continue
            if pred['direction'] == 'HOLD':
                continue

            actual_future_return = (combined['Close'].iloc[i + 5] - combined['Close'].iloc[i]) / combined['Close'].iloc[i]
            actual_direction = "UP" if actual_future_return > 0.005 else "DOWN"

            if pred['direction'] == actual_direction:
                correct += 1
            total += 1

    accuracy = (correct / total * 100) if total > 0 else 0
    return accuracy, total


def main():
    if not os.path.exists(DATA_DIR):
        print("Error: 'data/ohlcv' folder not found. Run import_data.py first.")
        return

    all_files = [f for f in os.listdir(DATA_DIR) if f.endswith('.csv') and not f.startswith('^')]
    if not all_files:
        print("Error: no stock data found in data/ohlcv. Run import_data.py first.")
        return

    sample_files = all_files[:SAMPLE_SIZE]
    print(f"Loading {len(sample_files)} stocks for model comparison...")

    symbol_dfs = []
    for f in sample_files:
        symbol = f.replace('.csv', '')
        path = os.path.join(DATA_DIR, f)
        try:
            df = pd.read_csv(path, index_col=0)[['Close', 'High', 'Low', 'Volume']].astype(float)
            if len(df) >= 700:  # need enough history for train + test + sequence window
                symbol_dfs.append((symbol, df))
        except Exception:
            continue

    print(f"Usable stocks (enough history): {len(symbol_dfs)}")
    if len(symbol_dfs) < 5:
        print("Not enough stocks with sufficient history to run a meaningful comparison.")
        return

    print("\nEvaluating Random Forest (ml_engine.py)...")
    rf_accuracy, rf_total = _evaluate_engine(MLEngine, symbol_dfs)
    print(f"  Random Forest accuracy: {rf_accuracy:.2f}% over {rf_total} predictions")

    print("\nEvaluating LSTM (lstm_engine.py) -- this takes longer...")
    lstm_accuracy, lstm_total = _evaluate_engine(LSTMEngine, symbol_dfs)
    print(f"  LSTM accuracy: {lstm_accuracy:.2f}% over {lstm_total} predictions")

    winner = "lstm" if lstm_accuracy > rf_accuracy else "ml"
    print(f"\n=== Winner: {'LSTM (Deep Learning)' if winner == 'lstm' else 'Random Forest'} ===")

    config = {
        "engine": winner,
        "rf_accuracy": round(rf_accuracy, 2),
        "lstm_accuracy": round(lstm_accuracy, 2),
        "rf_predictions": rf_total,
        "lstm_predictions": lstm_total,
        "compared_on_stocks": len(symbol_dfs)
    }
    with open(CONFIG_PATH, 'w') as f:
        json.dump(config, f, indent=4)
    print(f"Result saved to {CONFIG_PATH}. main.py and backtester.py will now use '{winner}'.")


if __name__ == "__main__":
    main()
