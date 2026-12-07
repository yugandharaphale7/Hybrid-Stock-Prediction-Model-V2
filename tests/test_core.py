import json
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from dcf_engine import run_dcf_from_local
from decision_engine import DecisionEngine
from ml_engine import MLEngine, TARGET_DEFINITION
from risk_manager import MarketRegime
from web_export import export_dashboard


class CoreRegressionTests(unittest.TestCase):
    def test_forward_return_uses_close_t_to_close_t_plus_5(self):
        close = pd.Series([100.0, 101, 102, 103, 104, 110, 111, 112])
        result = MLEngine.future_return(close)
        self.assertAlmostEqual(result.iloc[0], 0.10)
        self.assertTrue(result.iloc[-5:].isna().all())

    def test_model_artifact_version_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.getcwd()
            os.chdir(tmp)
            try:
                engine = MLEngine()
                os.makedirs("models")
                import joblib
                joblib.dump({"model": engine.model, "scaler": engine.scaler, "model_version": "1.0", "feature_version": engine.feature_version, "target_definition": TARGET_DEFINITION, "feature_names": engine.feature_names}, engine.get_model_path("TEST"))
                self.assertFalse(engine.load("TEST"))
            finally:
                os.chdir(old)

    def test_missing_vix_is_not_fabricated(self):
        nifty = pd.DataFrame({"Close": np.linspace(100, 300, 220)})
        regime = MarketRegime.get_regime(nifty, None, 55.0)
        self.assertIsNone(regime["vix"])
        self.assertEqual(regime["volatility"], "UNAVAILABLE")

    def test_non_applicable_dcf_has_no_valuation_or_score(self):
        result = run_dcf_from_local("BANK", 100.0, info_override={"operatingCashflow": -1, "capitalExpenditures": 0, "sharesOutstanding": 10}, vix=None)
        self.assertFalse(result["dcf_applicable"])
        self.assertIsNone(result["intrinsic_value"])
        signal = DecisionEngine().generate_signal({"direction": "HOLD", "confidence": 0, "rsi": 50}, result, {"trend": "UNAVAILABLE", "volatility": "UNAVAILABLE", "breadth": None}, "Neutral", volume_output=None)
        self.assertEqual(signal["components"]["dcf"], 0.0)

    def test_dcf_discounts_each_projected_period(self):
        result = run_dcf_from_local("GOOD", 100.0, info_override={"operatingCashflow": 100, "capitalExpenditures": 0, "sharesOutstanding": 1, "totalDebt": 0, "totalCash": 0}, vix=10)
        self.assertTrue(result["dcf_applicable"])
        self.assertGreater(result["intrinsic_value"], 0)
        self.assertEqual(result["discount_rate"], 0.11)

    def test_export_contains_all_signals_and_stocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = {
                "capital": 100000, "remaining": 100000, "recs": [{"symbol": "HOLDME", "action": "HOLD", "strength": 0.4, "raw_score": 40}],
                "undervalued_signals": [], "fair_value_signals": [{"symbol": "HOLDME", "action": "HOLD", "strength": 0.4, "raw_score": 40, "dcf": "Fair Value"}], "overvalued_signals": [],
                "all_stocks": [{"symbol": "HOLDME", "action": "HOLD", "status": "Successfully Processed", "analysis_status": {"ml": "Available"}, "coverage": 1}],
                "scan_stats": {"discovered": 1, "processed": 1}, "coverage": {"total": 1}, "tags": [], "positions": [], "volume_pulse": [], "indicators": [], "universe_size": 1, "scanned_count": 1,
            }
            result = export_dashboard(data, out_dir=tmp)
            payload = json.loads(Path(tmp, "dashboard.json").read_text())
            self.assertEqual(result["stock_count"], 1)
            self.assertEqual(payload["all_stocks"][0]["symbol"], "HOLDME")
            self.assertEqual(payload["all_signals"][0]["action"], "HOLD")


if __name__ == "__main__":
    unittest.main()
