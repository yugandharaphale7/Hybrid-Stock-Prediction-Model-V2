import os

import joblib
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

MODEL_VERSION = "2.0"
TARGET_DEFINITION = "Close[t+5] / Close[t] - 1"
FEATURE_VERSION = "technical-v1"

try:
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
    import tensorflow as tf
    from tensorflow.keras.callbacks import EarlyStopping
    from tensorflow.keras.layers import Dense, Dropout, LSTM
    from tensorflow.keras.models import Sequential, load_model
    tf.random.set_seed(42)
except ImportError:
    tf = None


class LSTMEngine:
    def __init__(self, seq_len=20):
        self.seq_len = seq_len
        self.model = None
        self.scaler = StandardScaler()
        self.feature_names = ["Mom_20", "Mom_50", "RSI", "MACD_Norm", "Volatility", "Vol_Change"]
        self.training_metadata = {}

    def get_model_path(self, symbol):
        return os.path.join("models", f"{symbol}_lstm.h5")

    def save(self, symbol):
        if self.model is not None:
            os.makedirs("models", exist_ok=True)
            self.model.save(self.get_model_path(symbol))
            joblib.dump({"scaler": self.scaler, "model_version": MODEL_VERSION, "feature_version": FEATURE_VERSION, "target_definition": TARGET_DEFINITION, "feature_names": self.feature_names, "training_metadata": self.training_metadata}, os.path.join("models", f"{symbol}_lstm_scaler.pkl"))

    def load(self, symbol):
        if tf is None:
            return False
        model_path = self.get_model_path(symbol)
        scaler_path = os.path.join("models", f"{symbol}_lstm_scaler.pkl")
        try:
            if not os.path.exists(model_path) or not os.path.exists(scaler_path):
                return False
            meta = joblib.load(scaler_path)
            if any(meta.get(k) != v for k, v in {"model_version": MODEL_VERSION, "feature_version": FEATURE_VERSION, "target_definition": TARGET_DEFINITION, "feature_names": self.feature_names}.items()):
                return False
            self.model = load_model(model_path)
            self.scaler = meta["scaler"]
            self.training_metadata = meta.get("training_metadata", {})
            return True
        except Exception:
            return False

    def _generate_features(self, df):
        close, volume = pd.to_numeric(df["Close"], errors="coerce"), pd.to_numeric(df["Volume"], errors="coerce")
        sma20, sma50 = close.rolling(20).mean(), close.rolling(50).mean()
        delta = close.diff(); gain = delta.where(delta > 0, 0).rolling(14).mean(); loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        return pd.DataFrame({"Mom_20": (close-sma20)/sma20, "Mom_50": (close-sma50)/sma50, "RSI": 100-(100/(1+gain/loss.replace(0, np.nan))), "MACD_Norm": ((close.ewm(12, adjust=False).mean()-close.ewm(26, adjust=False).mean())/close)*100, "Volatility": close.pct_change().rolling(20).std(), "Vol_Change": volume.pct_change().rolling(5).mean(), "Close": close})

    def train(self, df):
        if tf is None:
            return False
        feat = self._generate_features(df)
        fwd = feat["Close"].shift(-5).div(feat["Close"]).sub(1)
        feat["Target"] = (fwd > 0.005).astype(float); feat.loc[fwd.isna(), "Target"] = np.nan
        clean = feat.dropna(subset=self.feature_names + ["Target"])
        if len(clean) < 220:
            return False
        split = int(len(clean)*0.8); train = clean.iloc[:split]
        if train.Target.nunique() < 2:
            return False
        self.scaler.fit(train[self.feature_names]); x = self.scaler.transform(train[self.feature_names]); y = train.Target.astype(int).to_numpy()
        X = np.array([x[i-self.seq_len:i] for i in range(self.seq_len, len(x))]); Y = y[self.seq_len:]
        if len(X) < 100: return False
        self.model = Sequential([LSTM(32, input_shape=(self.seq_len, len(self.feature_names))), Dropout(0.2), Dense(16, activation="relu"), Dense(1, activation="sigmoid")])
        self.model.compile(optimizer="adam", loss="binary_crossentropy", metrics=["accuracy"])
        self.model.fit(X, Y, epochs=15, batch_size=32, verbose=0, callbacks=[EarlyStopping(monitor="loss", patience=3, restore_best_weights=True)])
        self.training_metadata = {"rows": len(train), "chronological_split": True, "train_end": str(train.index[-1])}
        return True

    def predict(self, df):
        feat = self._generate_features(df).dropna(subset=self.feature_names)
        if self.model is None or len(feat) < self.seq_len:
            return {"predicted_price": 0, "direction": "HOLD", "confidence": 0, "rsi": 50, "status": "Not Calculated"}
        x = self.scaler.transform(feat[self.feature_names].iloc[-self.seq_len:])
        prob = float(self.model.predict(np.expand_dims(x, 0), verbose=0)[0][0]); price = float(feat.Close.iloc[-1])
        direction = "UP" if prob > .5 else "DOWN"
        return {"predicted_price": round(price*(1.005 if direction == "UP" else .995),2), "direction": direction, "confidence": round(abs(prob-.5)*2,4), "rsi": round(float(feat.RSI.iloc[-1]),2), "status": "Available"}
