"""
电价预测模块 - 优化版
支持CSV读取、滑动窗口、早停回调、损失曲线绘制、模型保存
"""

import os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as _fm

def _setup_chinese_font():
    candidates = ['Microsoft YaHei', 'SimHei', 'SimSun', 'FangSong', 'KaiTi']
    available = {f.name for f in _fm.fontManager.ttflist}
    for font in candidates:
        if font in available:
            matplotlib.rcParams['font.family'] = font
            matplotlib.rcParams['axes.unicode_minus'] = False
            return
    for p in [r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\simhei.ttf']:
        if os.path.exists(p):
            _fm.fontManager.addfont(p)
            prop = _fm.FontProperties(fname=p)
            matplotlib.rcParams['font.family'] = prop.get_name()
            matplotlib.rcParams['axes.unicode_minus'] = False
            return
_setup_chinese_font()

from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_squared_error, mean_absolute_error
from tensorflow.keras.models import Sequential, load_model
from tensorflow.keras.layers import LSTM, Dense, Dropout, Input, MultiHeadAttention, LayerNormalization, GlobalAveragePooling1D, Add
from tensorflow.keras.optimizers import Adam
from tensorflow.keras.callbacks import EarlyStopping, ReduceLROnPlateau, ModelCheckpoint
from typing import Tuple, Optional
import warnings

warnings.filterwarnings('ignore')
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'


def load_from_csv(filepath: str) -> pd.DataFrame:
    """从CSV读取电价数据，格式：datetime,price，自动插值缺失值"""
    df = pd.read_csv(filepath, parse_dates=['datetime'])
    df = df.sort_values('datetime').reset_index(drop=True)
    df['price'] = df['price'].astype(float)
    df = df.set_index('datetime')
    full_range = pd.date_range(df.index.min(), df.index.max(), freq='h')
    df = df.reindex(full_range)
    missing = df['price'].isna().sum()
    if missing > 0:
        print(f"[预处理] 发现 {missing} 个缺失值，已线性插值")
        df['price'] = df['price'].interpolate(method='linear')
    return df.reset_index().rename(columns={'index': 'datetime'})


def create_sequences(prices: np.ndarray, lookback: int = 24,
                     forecast_horizon: int = 24,
                     extra_features: np.ndarray = None):
    """滑动窗口生成样本，y直接为未来完整N步序列"""
    min_len = lookback + forecast_horizon + 1
    if len(prices) < min_len:
        prices = np.tile(prices, (min_len // len(prices)) + 2)[:min_len + 10]
    X, y = [], []
    for i in range(len(prices) - lookback - forecast_horizon + 1):
        price_seq = prices[i: i + lookback].reshape(-1, 1)
        if extra_features is not None:
            feat_seq = extra_features[i: i + lookback]
            x_seq = np.concatenate([price_seq, feat_seq], axis=1)
        else:
            x_seq = price_seq
        X.append(x_seq)
        y.append(prices[i + lookback: i + lookback + forecast_horizon])
    return np.array(X), np.array(y)


class PricePredictor:
    """基于双层LSTM的电价预测器"""

    def __init__(self, lookback: int = 24, forecast_horizon: int = 24,
                 model_save_path: Optional[str] = None, use_attention: bool = True):
        self.lookback = lookback
        self.forecast_horizon = forecast_horizon
        self.model_save_path = model_save_path
        self.use_attention = True
        self.n_features = 5
        self.scaler = MinMaxScaler(feature_range=(0, 1))
        self.feat_scaler = MinMaxScaler(feature_range=(0, 1))
        self.model = None
        self.history: Optional[dict] = None
        self.is_trained: bool = False

    def _scale(self, prices: np.ndarray, fit: bool = True) -> np.ndarray:
        data = prices.reshape(-1, 1)
        return (self.scaler.fit_transform(data) if fit else self.scaler.transform(data)).flatten()

    def _inverse_scale(self, scaled: np.ndarray) -> np.ndarray:
        return self.scaler.inverse_transform(scaled.reshape(-1, 1)).flatten()

    def build_model(self) -> None:
        from tensorflow.keras.models import Model
        from tensorflow.keras.layers import (Input, LSTM, Dense, Dropout,
                                              MultiHeadAttention, LayerNormalization,
                                              GlobalAveragePooling1D, Add)
        n_feat = self.n_features
        inp = Input(shape=(self.lookback, n_feat), name='input')
        x = LSTM(128, activation='tanh', return_sequences=True)(inp)
        x = Dropout(0.2)(x)
        x = LSTM(64, activation='tanh', return_sequences=True)(x)
        x = Dropout(0.1)(x)
        if self.use_attention:
            attn_out = MultiHeadAttention(num_heads=4, key_dim=16, name='attention')(x, x)
            x = Add()([x, attn_out])
            x = LayerNormalization()(x)
        x = GlobalAveragePooling1D()(x)
        x = Dense(64, activation='relu')(x)
        x = Dropout(0.1)(x)
        x = Dense(32, activation='relu')(x)
        out = Dense(self.forecast_horizon, activation='linear', name='output')(x)
        self.model = Model(inputs=inp, outputs=out, name='LSTM_Attention_Predictor')
        self.model.compile(optimizer=Adam(learning_rate=0.001), loss='huber', metrics=['mae'])

    def train(self, prices: np.ndarray, epochs: int = 100, batch_size: int = 32,
              validation_split: float = 0.2, patience: int = 15, verbose: int = 1,
              extra_features: np.ndarray = None) -> dict:
        """训练模型，含早停和学习率衰减回调"""
        scaled = self._scale(prices, fit=True)
        feats_s = None
        if self.use_attention and extra_features is not None:
            try:
                feats_s = self.feat_scaler.fit_transform(extra_features)
                self.n_features = 1 + feats_s.shape[1]  # price + time features
            except Exception:
                feats_s = None
                self.n_features = 1
        else:
            self.n_features = 1
            self.use_attention = False
        X, y = create_sequences(scaled, self.lookback, self.forecast_horizon, feats_s)
        self.build_model()  # build AFTER n_features is finalized
        if verbose:
            self.model.summary()
        callbacks = [
            EarlyStopping(monitor='val_loss', patience=patience,
                          restore_best_weights=True, verbose=1),
            ReduceLROnPlateau(monitor='val_loss', factor=0.5,
                              patience=patience // 2, min_lr=1e-6, verbose=1),
        ]
        if self.model_save_path:
            os.makedirs(os.path.dirname(self.model_save_path) or '.', exist_ok=True)
            callbacks.append(ModelCheckpoint(filepath=self.model_save_path,
                                             monitor='val_loss', save_best_only=True))
        hist = self.model.fit(X, y, epochs=epochs, batch_size=batch_size,
                              validation_split=validation_split,
                              callbacks=callbacks, shuffle=True, verbose=verbose)
        self.history = hist.history
        self.is_trained = True
        print(f"[训练完成] 实际轮数: {len(self.history['loss'])}")
        return self.history


    def predict_sequence(self, recent_prices):
        """输入最近lookback小时原始电价，直接输出未来forecast_horizon小时预测序列"""
        if not self.is_trained:
            raise RuntimeError('模型未训练，请先调用train()')
        if len(recent_prices) != self.lookback:
            raise ValueError(f'输入长度须为{self.lookback}，实际为{len(recent_prices)}')
        scaled_input = self._scale(recent_prices, fit=False)
        if self.n_features > 1:
            hour = np.arange(self.lookback) % 24
            feats = np.column_stack([
                np.sin(2*np.pi*hour/24),
                np.cos(2*np.pi*hour/24),
                np.zeros(self.lookback),
                np.zeros(self.lookback)
            ])
            feats_s = self.feat_scaler.transform(feats) if hasattr(self.feat_scaler, "scale_") else feats
            x = np.concatenate([scaled_input.reshape(-1,1), feats_s], axis=1).reshape(1, self.lookback, self.n_features)
        else:
            x = scaled_input.reshape(1, self.lookback, 1)
        scaled_pred = self.model.predict(x, verbose=0)[0]
        return self._inverse_scale(scaled_pred)

    def predict_next_24h(self, prices_df, last_timestamp=None):
        """从DataFrame末尾取最近lookback条，预测未来24小时，返回带时间戳DataFrame"""
        import pandas as pd
        recent = prices_df['price'].values[-self.lookback:]
        predictions = self.predict_sequence(recent)
        if last_timestamp is None:
            last_timestamp = (pd.to_datetime(prices_df['datetime'].iloc[-1])
                              if 'datetime' in prices_df.columns
                              else pd.Timestamp.now().floor('h'))
        future_times = pd.date_range(start=last_timestamp + pd.Timedelta(hours=1),
                                     periods=self.forecast_horizon, freq='h')
        return pd.DataFrame({'datetime': future_times, 'predicted_price': predictions})

    def predict_multiple_steps(self, recent_prices, steps=24):
        """兼容旧接口"""
        if steps == self.forecast_horizon:
            return self.predict_sequence(recent_prices)
        import numpy as np
        predictions, current = [], recent_prices.copy()
        for _ in range(steps):
            inp = current[-self.lookback:]
            if len(inp) < self.lookback:
                inp = np.pad(inp, (self.lookback - len(inp), 0), mode='edge')
            predictions.append(self.predict_sequence(inp)[0])
            current = np.append(current, predictions[-1])
        return np.array(predictions)

    def predict(self, recent_prices):
        """兼容旧接口：返回第一步预测值"""
        return float(self.predict_sequence(recent_prices)[0])

    def evaluate(self, prices):
        """评估模型，返回MSE/MAE/RMSE/MAPE"""
        from sklearn.metrics import mean_squared_error, mean_absolute_error
        import numpy as np
        if not self.is_trained:
            raise RuntimeError('模型未训练')
        scaled = self._scale(prices, fit=False)
        # generate matching time features if model uses attention
        feats_eval = None
        if self.n_features > 1:
            n = len(prices)
            hours = np.arange(n) % 24
            weekdays = (np.arange(n) // 24) % 7
            feats_raw = np.column_stack([
                np.sin(2 * np.pi * hours / 24),
                np.cos(2 * np.pi * hours / 24),
                weekdays / 6.0,
                (weekdays >= 5).astype(float)
            ])
            try:
                feats_eval = self.feat_scaler.transform(feats_raw)
            except Exception:
                feats_eval = feats_raw
        X, y_true_s = create_sequences(scaled, self.lookback, self.forecast_horizon, feats_eval)
        y_pred_s = self.model.predict(X, verbose=0)
        y_true = self._inverse_scale(y_true_s.flatten())
        y_pred = self._inverse_scale(y_pred_s.flatten())
        mse  = mean_squared_error(y_true, y_pred)
        mae  = mean_absolute_error(y_true, y_pred)
        rmse = float(np.sqrt(mse))
        mask = y_true != 0
        mape = float(np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100)
        return {'mse': float(mse), 'mae': float(mae), 'rmse': rmse, 'mape': mape}

    def plot_loss(self, save_path=None):
        """绘制训练/验证损失曲线"""
        import matplotlib.pyplot as plt
        if self.history is None:
            raise RuntimeError('尚无训练历史')
        epochs = range(1, len(self.history['loss']) + 1)
        fig, axes = plt.subplots(1, 2, figsize=(12, 4))
        fig.suptitle('LSTM电价预测 - 训练过程', fontsize=14, fontweight='bold')
        axes[0].plot(epochs, self.history['loss'],     label='训练损失', color='#2980b9', lw=2)
        axes[0].plot(epochs, self.history['val_loss'], label='验证损失', color='#e74c3c', lw=2, ls='--')
        axes[0].set_title('Huber Loss'); axes[0].set_xlabel('训练轮数')
        axes[0].legend(); axes[0].grid(True, alpha=0.3)
        axes[1].plot(epochs, self.history['mae'],     label='训练MAE', color='#27ae60', lw=2)
        axes[1].plot(epochs, self.history['val_mae'], label='验证MAE', color='#f39c12', lw=2, ls='--')
        axes[1].set_title('MAE'); axes[1].set_xlabel('训练轮数')
        axes[1].legend(); axes[1].grid(True, alpha=0.3)
        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f'[可视化] 损失曲线已保存: {save_path}')
        else:
            plt.show()
        plt.close()

    def plot_prediction(self, history_prices, predicted_prices, save_path=None):
        """绘制历史电价vs预测电价对比图"""
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(12, 5))
        hx = range(len(history_prices))
        px = range(len(history_prices), len(history_prices) + len(predicted_prices))
        ax.plot(hx, history_prices,   label='历史电价', color='#3498db', lw=2)
        ax.plot(px, predicted_prices, label='预测电价', color='#e74c3c', lw=2, ls='--', marker='o', markersize=4)
        ax.axvline(x=len(history_prices)-1, color='#95a5a6', ls=':', lw=1.5, label='预测起点')
        ax.set_title('电价预测结果', fontsize=14, fontweight='bold')
        ax.set_xlabel('时间步（小时）'); ax.set_ylabel('电价（元/kWh）')
        ax.legend(); ax.grid(True, alpha=0.3)
        plt.tight_layout()
        if save_path:
            plt.savefig(save_path, dpi=150, bbox_inches='tight')
            print(f'[可视化] 预测图已保存: {save_path}')
        else:
            plt.show()
        plt.close()

    def save(self, path):
        """保存模型到.keras文件"""
        if not self.is_trained:
            raise RuntimeError('模型未训练')
        self.model.save(path)
        print(f'[保存] 模型已保存至: {path}')

    def load(self, path):
        """从.keras文件加载模型"""
        from tensorflow.keras.models import load_model
        self.model = load_model(path)
        self.is_trained = True
        print(f'[加载] 模型已从 {path} 加载')


def train_price_model(prices_df, epochs=50):
    import numpy as np
    predictor = PricePredictor(lookback=24, forecast_horizon=24, use_attention=True)
    # Build time features from timestamp column
    tc = 'datetime' if 'datetime' in prices_df.columns else 'timestamp'
    if tc in prices_df.columns:
        hours = prices_df[tc].apply(lambda x: x.hour if hasattr(x, 'hour') else 0).values
        weekdays = prices_df[tc].apply(lambda x: x.weekday() if hasattr(x, 'weekday') else 0).values
        extra = np.column_stack([
            np.sin(2 * np.pi * hours / 24),
            np.cos(2 * np.pi * hours / 24),
            weekdays / 6.0,
            (weekdays >= 5).astype(float)
        ])
    else:
        extra = None
        predictor.use_attention = False
        predictor.n_features = 1
    predictor.train(prices_df['price'].values, epochs=epochs, verbose=0, extra_features=extra)
    return predictor


if __name__ == '__main__':
    import sys, os
    sys.stdout.reconfigure(encoding='utf-8')
    sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    from src.data_fetcher import fetch_data

    print('=' * 50)
    print('LSTM 电价预测模型 - 完整测试')
    print('=' * 50)

    # 1. 获取数据
    prices_df, _ = fetch_data(days=3)
    print(f'数据点数: {len(prices_df)}')

    # 2. 训练（最多50轮，含早停）
    print('[训练] 开始训练 LSTM 模型...')
    predictor = PricePredictor(lookback=24, forecast_horizon=24)
    predictor.train(prices_df['price'].values, epochs=50, patience=10, verbose=0)

    # 3. 预测未来24小时
    print('[预测] 未来 24 小时电价:')
    pred_df = predictor.predict_next_24h(prices_df)
    print(pred_df.to_string(index=False))

    # 4. 评估
    print('[评估] 模型指标:')
    metrics = predictor.evaluate(prices_df['price'].values)
    for k, v in metrics.items():
        print(f'  {k.upper()}: {v:.6f}')

    # 5. 绘图
    predictor.plot_loss(save_path='loss_curve.png')
    predictor.plot_prediction(
        history_prices=prices_df['price'].values[-48:],
        predicted_prices=pred_df['predicted_price'].values,
        save_path='prediction_plot.png'
    )
    print('[完成] 图表已保存至项目根目录')
