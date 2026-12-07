# Architecture Reference

One-line summary of each file in the repository:

- `main.py`: Orchestrates data loading, two-pass strongest-first capital allocation, terminal rendering, and web JSON export.
- `dashboard.py`: Renders the responsive `rich` terminal UI (`BloombergTerminal`) with Indian rupee formatting and ASCII fallback.
- `decision_engine.py`: Combines ML, DCF, Regime, Smart Money, Volume, and Sector into a confluence score and component breakdown.
- `dcf_engine.py`: Computes 5-year FCF intrinsic value with VIX-adjusted WACC and `dcf_applicable` / `dcf_note` flags.
- `ml_engine.py`: Trains, saves, loads, and predicts 5-day direction/confidence using a per-stock Random Forest model.
- `lstm_engine.py`: Optional TensorFlow/Keras LSTM predictor (loaded only when `model_config.json` selects `lstm`).
- `smart_money_engine.py`: Detects 20-day OBV Accumulation, Distribution, or Neutral institutional flow.
- `volume_engine.py`: Measures today's Relative Volume (RVOL) to score volume confirmation or rejection.
- `risk_manager.py`: Computes `MarketRegime` (Nifty trend, India VIX, breadth) and ATR-based position sizing.
- `web_export.py`: Exports `web/data/dashboard.json` and 250-day OHLCV/indicator JSONs in `web/data/prices/`.
- `serve_dashboard.py`: Standard-library HTTP server serving `./web` on `http://localhost:8000` with `Cache-Control: no-store`.
- `import_data.py`: Downloads NSE/BSE OHLCV CSVs and fundamental JSONs into `data/`.
- `diagnose_dcf.py`: Read-only diagnostic script that categorizes why DCF is not applicable across scanned stocks.
- `market_holidays.json`: User-editable list of NSE market holidays (`YYYY-MM-DD`).
- `run_dashboard.bat`: Windows batch script to run `main.py` followed by `serve_dashboard.py`.
- `web/index.html`: Single-page Bloomberg-style terminal UI (`F1`–`F5` views and stock detail drawer).
- `web/css/style.css`: Dark monospace theme, tabular numeric alignment, and custom dark scrollbars.
- `web/js/app.js`: Client-side state, sorting/filtering, custom symbol autocomplete, and TradingView/Chart.js rendering.
- `web/data/sample_dashboard.json`: Sample JSON payload for testing the web UI without running a full scan.
