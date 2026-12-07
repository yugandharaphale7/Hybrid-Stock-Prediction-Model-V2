# Hybrid Stock Prediction Model

An end-to-end NSE/BSE quantitative research and trading-signal terminal that combines Discounted Cash Flow (DCF) valuation, machine learning direction/confidence, Smart Money (OBV) flow, relative volume confirmation, and market regime filtering into a single confluence score, with both a `rich` terminal UI and a Bloomberg-style web dashboard.

## Features

- **5 Analytical Engines**: DCF Valuation, ML (Random Forest), Smart Money (20-day OBV), Volume Confirmation (RVOL), and Market Regime (Nifty 50 trend, India VIX, live breadth).
- **Confluence Scoring**: Weighted point system (`-100` to `+100`+) with explicit `BUY` (`> +30`), `SELL` (`< -30`), and `HOLD` thresholds.
- **Valuation-Based Exits**: `TRAIL arms` (at 1x stop distance) for Undervalued longs and Overvalued shorts; `FIXED TP (5D/2.5R)` for Fair Value setups.
- **Strongest-First Capital Allocation**: Two-pass portfolio sizing against `TOTAL_CAPITAL` (`₹1,00,000.00` default), funding the highest-conviction signals first.
- **Rich Terminal UI**: Responsive `rich` dashboard with Indian rupee grouping, market/freshness status, top 10 recommendations, open positions, valuation buckets, indicator snapshot, volume pulse, and risk summary.
- **Interactive Web Dashboard**: Vanilla HTML/CSS/JS Bloomberg-style terminal with Overview, All Stocks, Signals, Positions, Volume, and Method views; searchable stock details, sortable/filterable signals, CSV export, and TradingView/Chart.js visuals.

## Architecture

```text
+-------------------------------------------------------------------+
| 1. DATA INGESTION (import_data.py)                                |
|    all_stocks.csv -> data/ohlcv/*.csv + data/fundamentals/*.json  |
+-------------------------------------------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
| 2. ANALYTICAL ENGINES                                             |
|    dcf_engine | ml_engine | smart_money_engine | volume_engine    |
|                         + risk_manager (MarketRegime)             |
+-------------------------------------------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
| 3. DECISION & SIZING (decision_engine.py, risk_manager.py)        |
|    Confluence Score -> Pass 1 Sizing -> Pass 2 Strongest-First    |
+-------------------------------------------------------------------+
                                  |
                 +----------------+----------------+
                 v                                 v
+---------------------------------+ +-------------------------------+
| 4a. TERMINAL UI (dashboard.py)  | | 4b. WEB UI (web_export.py,    |
|     rich Console & Panels       | |     serve_dashboard.py, web/) |
+---------------------------------+ +-------------------------------+
```

## Quick Start

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# First run: downloads NSE/BSE OHLCV & fundamentals (30-60+ min, requires internet)
python import_data.py

# Run signal scan, terminal dashboard, and web JSON export (2-6 min)
python main.py

# Launch the interactive web dashboard (opens http://localhost:8000)
python serve_dashboard.py
```

*(Optional)* For LSTM mode on Python 3.9–3.12: `pip install -r requirements-lstm.txt`.

## Project Structure

```text
.
├── main.py                   # Two-pass scanner, allocator, and orchestrator
├── dashboard.py              # Rich-based terminal UI (BloombergTerminal)
├── decision_engine.py        # Multi-engine confluence scorer
├── dcf_engine.py             # 5-year FCF DCF valuation with dynamic WACC
├── ml_engine.py              # Random Forest predictor
├── lstm_engine.py            # Optional LSTM predictor
├── smart_money_engine.py     # 20-day OBV accumulation/distribution engine
├── volume_engine.py          # Relative volume (RVOL) confirmation engine
├── risk_manager.py           # MarketRegime & ATR-based position sizing
├── web_export.py             # Exports web/data/dashboard.json & prices/*.json
├── serve_dashboard.py        # Local HTTP server for ./web
├── import_data.py            # Downloads OHLCV & fundamentals data
├── diagnose_dcf.py           # Read-only DCF coverage diagnostic
├── market_holidays.json      # NSE holiday list (YYYY-MM-DD)
├── requirements.txt          # Core dependencies (no TensorFlow)
├── requirements-lstm.txt     # Optional TensorFlow dependency
├── run_dashboard.bat         # Windows helper: main.py -> serve_dashboard.py
├── docs/
│   ├── ARCHITECTURE.md       # One-line-per-file architecture reference
│   └── screenshots/          # Dashboard screenshots
└── web/
    ├── index.html            # Bloomberg-style web terminal
    ├── css/style.css         # Dark theme, tabular layout, custom scrollbars
    ├── js/app.js             # Views (F1-F5), charts, search, detail drawer
    └── data/
        └── sample_dashboard.json
```

## Screenshots

- Overview: `docs/screenshots/overview.png`
- Signals: `docs/screenshots/signals.png`
- Stock Detail: `docs/screenshots/stock_detail.png`
- Terminal UI: `docs/screenshots/terminal.png`

## Methodology Summary

- **Score Weights**: ML (`±35`), DCF (`±25`, Fair Value `+12`), Market Regime (`-36` to `+33`), Smart Money (`±15`), Volume (`±10`), Sector (`±5`, inactive).
- **Signal Thresholds**: `BUY` if `raw_score > +30`, `SELL` if `raw_score < -30`, else `HOLD`.
- **Exit Rules**: Undervalued `BUY` and Overvalued `SELL` use `TRAIL arms` at `1x` stop distance (the larger of `1.5x ATR` or `2%` of price); Fair Value uses `FIXED TP (5D/2.5R)`.
- **Risk Rules**: `2.0%` max risk per trade against `TOTAL_CAPITAL`, `5%–15%` max position allocation, funded strongest-first in Pass 2.

## Honest Limitations

- **Short-selling in India**: Retail positional shorting in cash equities is restricted in India (intraday MIS or F&O segment required for non-F&O names).
- **Overnight gaps**: Stop-loss and limit-trigger assumptions can experience slippage on gap opens.
- **No sector cap**: Strongest-first capital allocation does not enforce sector diversification limits.
- **DCF applicability**: DCF not applicable (negative free cash flow, banks, or missing fundamentals) is shown explicitly and contributes no valuation points.
- **LSTM status**: Random Forest is the active model; an LSTM module exists and `model_comparison.py` can select it, but it has not been benchmarked yet.
- **No historical backtest**: The forward predictor extrapolates 5-day prices only.
- **Price cap constraint**: With `₹1,00,000` capital and a `5%` position cap, stocks priced above `₹5,000` can never be funded.
- **All Stocks ledger**: The web dashboard exposes every discovered stock, including insufficient-data and partial-analysis statuses; detailed price history is loaded only when a stock is opened.
- **Short signals**: SELL recommendations are hypothetical short signals and are not treated as executable funded positions.

## Team & Guide

- **Team**: *[Add team member names here]*
- **Guide**: *[Add project guide name here]*

---

*Educational project - not investment advice.*
