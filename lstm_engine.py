import os
import joblib
# Quiet down TensorFlow's verbose startup logs before importing it
os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL', '3')

import pandas as pd
import numpy as np
from sklearn.preprocessing import StandardScaler

import tensorflow as tf
from tensorflow.keras.models import Sequential, load_model
from tensorflow.keras.layers import LSTM, Dense, Dropout
from tensorflow.keras.callbacks import EarlyStopping

tf.random.set_seed(42)


class LSTMEngine:
    """
    Deep learning counterpart to MLEngine (Random Forest).
    Same public interface -- train(df) and predict(df) -- and the same
    output dict shape, so it's a drop-in replacement anywhere MLEngine
    is used (main.py, backtester.py, decision_engine.py).

    Key difference: instead of judging each day independently (like the
    Random Forest), the LSTM looks at a SEQUENCE of the last `seq_len`
    days of features at once, to learn patterns that unfold over time.
    """

    def __init__(self, seq_len=20):
        self.seq_len = seq_len
        self.model = None
        self.scaler = StandardScaler()
        self.feature_names = ['Mom_20', 'Mom_50', 'RSI', 'MACD_Norm', 'Volatility', 'Vol_Change']

    def get_model_path(self, symbol):
        return os.path.join('models', f"{symbol}_lstm.h5")

    def save(self, symbol):
        if self.model:
            os.makedirs('models', exist_ok=True)
            # Save both model architecture and weights
            self.model.save(self.get_model_path(symbol))
            # Save the scaler separately using joblib
            joblib.dump(self.scaler, os.path.join('models', f"{symbol}_lstm_scaler.pkl"))

    def load(self, symbol):
        model_path = self.get_model_path(symbol)
        scaler_path = os.path.join('models', f"{symbol}_lstm_scaler.pkl")
        if os.path.exists(model_path) and os.path.exists(scaler_path):
            try:
                self.model = load_model(model_path)
                self.scaler = joblib.load(scaler_path)
                return True
            except Exception:
                return False
        return False

    def _generate_features(self, df):
        # Identical feature engineering to ml_engine.py, so both models
        # are compared on a level playing field.
        close = df['Close']
        volume = df['Volume']

        sma_20 = close.rolling(window=20).mean()
        sma_50 = close.rolling(window=50).mean()
        mom_20 = (close - sma_20) / sma_20
        mom_50 = (close - sma_50) / sma_50

        delta = close.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))

        ema_12 = close.ewm(span=12, adjust=False).mean()
        ema_26 = close.ewm(span=26, adjust=False).mean()
        macd_norm = ((ema_12 - ema_26) / close) * 100

        volatility = close.pct_change().rolling(window=20).std()
        vol_change = volume.pct_change().rolling(5).mean()

        return pd.DataFrame({
            'Mom_20': mom_20, 'Mom_50': mom_50, 'RSI': rsi,
            'MACD_Norm': macd_norm, 'Volatility': volatility, 'Vol_Change': vol_change,
            'Close': close
        })

    def _build_sequences(self, X_scaled, y=None):
        """Turn a flat array of daily features into overlapping windows
        of length seq_len, which is the shape an LSTM expects:
        (num_samples, seq_len, num_features)."""
        X_seq, y_seq = [], []
        for i in range(self.seq_len, len(X_scaled)):
            X_seq.append(X_scaled[i - self.seq_len:i])
            if y is not None:
                y_seq.append(y[i])
        X_seq = np.array(X_seq)
        y_seq = np.array(y_seq) if y is not None else None
        return X_seq, y_seq

    def _build_model(self, n_features):
        model = Sequential([
            LSTM(32, input_shape=(self.seq_len, n_features), return_sequences=False),
            Dropout(0.2),
            Dense(16, activation='relu'),
            Dense(1, activation='sigmoid')
        ])
        model.compile(optimizer='adam', loss='binary_crossentropy', metrics=['accuracy'])
        return model

    def train(self, df):
        df_feat = self._generate_features(df)
        future_return = df_feat['Close'].shift(-5).pct_change(5)
        df_feat['Target'] = (future_return > 0.005).astype(int)

        df_clean = df_feat.dropna(subset=self.feature_names + ['Target'])
        if len(df_clean) < 500 + self.seq_len:
            return False

        X = df_clean[self.feature_names].values
        y = df_clean['Target'].values

        self.scaler.fit(X)
        X_scaled = self.scaler.transform(X)

        X_seq, y_seq = self._build_sequences(X_scaled, y)
        if len(X_seq) < 100:
            return False

        self.model = self._build_model(n_features=len(self.feature_names))

        # EarlyStopping keeps training fast and avoids overfitting on
        # a single stock's limited history.
        early_stop = EarlyStopping(monitor='loss', patience=3, restore_best_weights=True)
        self.model.fit(
            X_seq, y_seq,
            epochs=15,
            batch_size=32,
            verbose=0,
            callbacks=[early_stop]
        )
        return True

    def predict(self, df):
        df_feat = self._generate_features(df)
        df_clean = df_feat.dropna(subset=self.feature_names)

        if df_clean.empty or len(df_clean) < self.seq_len or self.model is None:
            return {'predicted_price': 0, 'direction': 'HOLD', 'confidence': 0.5, 'rsi': 50}

        last_window = df_clean[self.feature_names].values[-self.seq_len:]
        last_window_scaled = self.scaler.transform(last_window)
        X_input = np.expand_dims(last_window_scaled, axis=0)  # shape (1, seq_len, n_features)

        prob_up = float(self.model.predict(X_input, verbose=0)[0][0])

        current_price = df_clean['Close'].iloc[-1]
        rsi = df_clean['RSI'].iloc[-1]

        direction = "UP" if prob_up > 0.5 else "DOWN"
        confidence = abs(prob_up - 0.5) * 2

        return {
            'predicted_price': round(current_price * (1 + (0.005 if direction == "UP" else -0.005)), 2),
            'direction': direction,
            'confidence': round(confidence, 2),
            'rsi': round(rsi, 2)
        }