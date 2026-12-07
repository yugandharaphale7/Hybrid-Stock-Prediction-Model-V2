import json
import os

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler


MODEL_VERSION = "2.0"
TARGET_DEFINITION = "Close[t+5] / Close[t] - 1"
FEATURE_VERSION = "technical-v1"


class MLEngine:
    """Leakage-safe Random Forest classifier for five-session direction."""

    def __init__(self):
        self.model = RandomForestClassifier(
            n_estimators=50,
            random_state=42,
            n_jobs=-1,
            max_depth=6,
            class_weight="balanced",
            max_samples=0.5,
        )
        self.scaler = StandardScaler()
        self.feature_names = ["Mom_20", "Mom_50", "RSI", "MACD_Norm", "Volatility", "Vol_Change"]
        self.model_version = MODEL_VERSION
        self.feature_version = FEATURE_VERSION
        self.target_definition = TARGET_DEFINITION
        self.training_metadata = {}

    def get_model_path(self, symbol):
        return os.path.join("models", f"{symbol}_rf.pkl")

    @staticmethod
    def future_return(close, horizon=5):
        """Return from close[t] to close[t+horizon], without future leakage."""
        return close.shift(-horizon).div(close).sub(1.0)

    def save(self, symbol):
        if self.model is None:
            return
        os.makedirs("models", exist_ok=True)
        joblib.dump(
            {
                "model": self.model,
                "scaler": self.scaler,
                "model_version": self.model_version,
                "feature_version": self.feature_version,
                "target_definition": self.target_definition,
                "feature_names": self.feature_names,
                "training_metadata": self.training_metadata,
            },
            self.get_model_path(symbol),
        )

    def load(self, symbol):
        path = self.get_model_path(symbol)
        if not os.path.exists(path):
            return False
        try:
            data = joblib.load(path)
            required = {
                "model_version": self.model_version,
                "feature_version": self.feature_version,
                "target_definition": self.target_definition,
                "feature_names": self.feature_names,
            }
            if any(data.get(k) != v for k, v in required.items()):
                return False
            self.model = data["model"]
            self.scaler = data["scaler"]
            self.training_metadata = data.get("training_metadata", {})
            return True
        except Exception:
            return False

    def _generate_features(self, df):
        close = pd.to_numeric(df["Close"], errors="coerce")
        volume = pd.to_numeric(df["Volume"], errors="coerce")
        sma_20 = close.rolling(20).mean()
        sma_50 = close.rolling(50).mean()
        mom_20 = (close - sma_20) / sma_20
        mom_50 = (close - sma_50) / sma_50
        delta = close.diff()
        gain = delta.where(delta > 0, 0).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rsi = 100 - (100 / (1 + gain / loss.replace(0, np.nan)))
        ema_12 = close.ewm(span=12, adjust=False).mean()
        ema_26 = close.ewm(span=26, adjust=False).mean()
        macd_norm = ((ema_12 - ema_26) / close) * 100
        volatility = close.pct_change().rolling(20).std()
        vol_change = volume.pct_change().rolling(5).mean()
        return pd.DataFrame({
            "Mom_20": mom_20, "Mom_50": mom_50, "RSI": rsi,
            "MACD_Norm": macd_norm, "Volatility": volatility,
            "Vol_Change": vol_change, "Close": close,
        })

    def train(self, df):
        df_feat = self._generate_features(df)
        df_feat["Target"] = (self.future_return(df_feat["Close"]) > 0.005).astype(float)
        # The last five rows have no known future outcome and must not be labels.
        df_feat.loc[self.future_return(df_feat["Close"]).isna(), "Target"] = np.nan
        clean = df_feat.dropna(subset=self.feature_names + ["Target"]).copy()
        if len(clean) < 200:
            return False
        split = max(1, int(len(clean) * 0.8))
        train = clean.iloc[:split]
        if train["Target"].nunique() < 2:
            return False
        X_train = train[self.feature_names]
        y_train = train["Target"].astype(int)
        self.scaler.fit(X_train)
        self.model.fit(self.scaler.transform(X_train), y_train)
        self.training_metadata = {
            "rows": int(len(train)),
            "chronological_split": True,
            "train_end": str(train.index[-1]),
            "holdout_rows": int(len(clean) - split),
        }
        return True

    def predict(self, df):
        features = self._generate_features(df)
        clean = features.dropna(subset=self.feature_names)
        if clean.empty or not hasattr(self.model, "predict_proba"):
            return {"predicted_price": 0, "direction": "HOLD", "confidence": 0.0, "rsi": 50, "status": "Not Calculated"}
        last = self.scaler.transform(clean[self.feature_names].iloc[-1:])
        proba = self.model.predict_proba(last)[0]
        prob_up = float(proba[1]) if len(proba) > 1 else 0.5
        current_price = float(clean["Close"].iloc[-1])
        rsi = float(clean["RSI"].iloc[-1])
        direction = "UP" if prob_up > 0.5 else "DOWN"
        return {
            "predicted_price": round(current_price * (1.005 if direction == "UP" else 0.995), 2),
            "direction": direction,
            "confidence": round(abs(prob_up - 0.5) * 2, 4),
            "rsi": round(rsi, 2),
            "status": "Available",
        }
