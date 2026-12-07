import yfinance as yf
import pandas as pd
import os
import json
import time

def _is_file_stale(file_path, max_age_days=30):
    """Returns True if the file doesn't exist or is older than max_age_days."""
    if not os.path.exists(file_path):
        return True
    file_age_seconds = time.time() - os.path.getmtime(file_path)
    return (file_age_seconds / 86400) > max_age_days

def fetch_fundamentals(symbol, folder='data/fundamentals', max_retries=3):
    info_path = os.path.join(folder, f"{symbol}_info.json")
    
    # PERFORMANCE BOOST: Skip API call if we downloaded this in the last 30 days
    if not _is_file_stale(info_path, max_age_days=90):
        return None # Returning None safely triggers the "skip" logic in import_data.py

    # Same fix as data_fetcher.py: 'symbol' already includes the correct
    # .NS / .BO suffix from all_stocks.csv's yf_ticker column, so use it as-is.
    ticker = symbol
    stock = yf.Ticker(ticker)
    
    # Yahoo Finance's .info endpoint gets rate-limited far more aggressively
    # than plain price history, especially across a large universe like this.
    # Retry with increasing backoff before giving up on a stock entirely.
    last_error = None
    for attempt in range(max_retries):
        try:
            cashflow = stock.cashflow
            balance_sheet = stock.balance_sheet
            income_stmt = stock.financials
            info = stock.info

            # A rate-limited or empty response often comes back as a near-empty
            # dict rather than raising an exception -- catch that case too.
            if not info or len(info) < 5:
                raise ValueError("Empty/invalid info response (likely rate-limited)")

            # Clean info dict to prevent JSON serialization errors (dates, tuples, etc.)
            clean_info = {}
            for k, v in info.items():
                if isinstance(v, (str, int, float, bool)) or v is None:
                    clean_info[k] = v
                else:
                    clean_info[k] = str(v) # Convert complex types to string

            return {
                'cashflow': cashflow,
                'balance_sheet': balance_sheet,
                'income_stmt': income_stmt,
                'info': clean_info
            }
        except Exception as e:
            last_error = e
            if attempt < max_retries - 1:
                time.sleep(2 ** (attempt + 1))  # 2s, then 4s backoff before retrying

    print(f"  -> Error fetching fundamentals for {ticker} after {max_retries} attempts: {last_error}")
    return None

def save_fundamentals(fundamentals, symbol, folder='data/fundamentals'):
    if not os.path.exists(folder):
        os.makedirs(folder)
    
    for key in ['cashflow', 'balance_sheet', 'income_stmt']:
        if fundamentals[key] is not None and not fundamentals[key].empty:
            path = os.path.join(folder, f"{symbol}_{key}.csv")
            fundamentals[key].to_csv(path)
    
    info_path = os.path.join(folder, f"{symbol}_info.json")
    with open(info_path, 'w') as f:
        json.dump(fundamentals['info'], f, indent=4)