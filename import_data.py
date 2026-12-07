import pandas as pd
import os
import time
from data_fetcher import fetch_ohlcv
from fundamental_fetcher import fetch_fundamentals, save_fundamentals

def bulk_import():
    constituents_path = 'all_stocks.csv'
    if not os.path.exists(constituents_path):
        print("Error: all_stocks.csv not found.")
        return
        
    df = pd.read_csv(constituents_path)
    symbols = df['yf_ticker'].dropna().unique().tolist()
    
    print("=== Starting Smart Bulk Import ===")
    os.makedirs('data/ohlcv', exist_ok=True)
    os.makedirs('data/fundamentals', exist_ok=True)
    
    # Fetch Index and VIX (Saving is now handled automatically inside fetch_ohlcv)
    print("Checking Index Data (^NSEI, ^INDIAVIX)...")
    fetch_ohlcv("^NSEI")
    fetch_ohlcv("^INDIAVIX")
    
    fundamentals_ok = 0
    fundamentals_failed = 0
    
    for i, symbol in enumerate(symbols):
        print(f"[{i+1}/{len(symbols)}] {symbol}...", end=" ", flush=True)
        
        downloaded_something = False
        
        # 1. Check OHLCV Prices
        ohlcv_res = fetch_ohlcv(symbol)
        if ohlcv_res is not None:
            print("Prices updated.", end=" ", flush=True)
            downloaded_something = True
            
        # 2. Check Fundamentals
        funda_res = fetch_fundamentals(symbol)
        if funda_res is not None:
            # FIX: this was being fetched but never saved to disk -- that's
            # why DCF showed "N/A" for almost every stock even on a
            # successful fetch. Now it's actually written to data/fundamentals/.
            save_fundamentals(funda_res, symbol)
            print("Fundamentals updated.", end=" ", flush=True)
            downloaded_something = True
            fundamentals_ok += 1
        elif not os.path.exists(os.path.join('data/fundamentals', f"{symbol}_info.json")):
            # Only count as a real failure if we still have no data at all for
            # this symbol (funda_res is also None when the file is simply
            # fresh/not stale yet -- that's not a failure, just a skip).
            fundamentals_failed += 1
            
        if not downloaded_something:
            print("Up to date.", flush=True)
        else:
            print("", flush=True) # Just a newline
            # ONLY sleep if we actually made an API call to respect Yahoo limits

    total_with_fundamentals = sum(
        1 for s in symbols if os.path.exists(os.path.join('data/fundamentals', f"{s}_info.json"))
    )
    print("\n=== Import Complete ===")
    print(f"Fundamentals coverage: {total_with_fundamentals}/{len(symbols)} stocks "
          f"({total_with_fundamentals/len(symbols)*100:.1f}%) have valuation data available.")
    if fundamentals_failed > 0:
        print(f"{fundamentals_failed} stocks failed after retries this run -- re-running "
              f"import_data.py again will retry only those, not the whole universe.")

if __name__ == "__main__":
    bulk_import()