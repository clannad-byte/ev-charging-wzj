"""
数据获取模块
用于获取电价数据和生成模拟充电需求数据
"""

import numpy as np
import pandas as pd
from datetime import datetime, timedelta
import requests
from typing import Tuple, Dict


class DataFetcher:
    """数据获取类"""
    
    def __init__(self, days: int = 7):
        """
        初始化数据获取器
        
        Args:
            days: 获取数据的天数
        """
        self.days = days
        self.hours_per_day = 24
        self.total_hours = days * self.hours_per_day
    
    def generate_mock_electricity_prices(self) -> pd.DataFrame:
        """
        China national TOU pricing (NDRC standard):
        Peak   0.8983 yuan/kWh  08-11, 18-21
        Mid    0.5676 yuan/kWh  12-17, 22-23
        Valley 0.3369 yuan/kWh  00-07
        """
        PEAK, MID, VALLEY = 0.8983, 0.5676, 0.3369
        start_time = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        timestamps = [start_time + timedelta(hours=i) for i in range(self.total_hours)]
        prices = []
        for ts in timestamps:
            h = ts.hour
            # Base TOU tier
            if 8 <= h <= 11 or 18 <= h <= 21:
                base = PEAK
            elif 12 <= h <= 17 or 22 <= h <= 23:
                base = MID
            else:
                base = VALLEY
            # Smooth transitions near tier boundaries
            transitions = {7: VALLEY+(MID-VALLEY)*0.5, 8: MID+(PEAK-MID)*0.3,
                           11: PEAK-(PEAK-MID)*0.3, 12: MID+(PEAK-MID)*0.2,
                           17: MID+(PEAK-MID)*0.3, 18: MID+(PEAK-MID)*0.6,
                           21: PEAK-(PEAK-MID)*0.4, 22: MID+(MID-VALLEY)*0.3,
                           23: MID-(MID-VALLEY)*0.2}
            if h in transitions:
                base = transitions[h]
            # Daily load curve: morning rise, noon dip, evening peak
            load_curve = (0.03 * np.sin(np.pi * (h - 6) / 12)
                          + 0.015 * np.sin(np.pi * h / 6))
            # Random noise ~1.5%
            noise = np.random.normal(0, base * 0.015)
            price = round(max(VALLEY * 0.9, base + load_curve + noise), 4)
            prices.append(price)
        df = pd.DataFrame({'timestamp': timestamps, 'price': prices})
        df['hour_sin']   = np.sin(2 * np.pi * df['timestamp'].dt.hour / 24)
        df['hour_cos']   = np.cos(2 * np.pi * df['timestamp'].dt.hour / 24)
        df['weekday']    = df['timestamp'].dt.weekday / 6.0
        df['is_weekend'] = (df['timestamp'].dt.weekday >= 5).astype(float)
        return df

    def generate_mock_charging_demand(self) -> pd.DataFrame:
        """
        生成模拟充电需求数据
        模拟电动车用户的充电行为：早晨和晚间充电需求高
        """
        start_time = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        timestamps = [start_time + timedelta(hours=i) for i in range(self.total_hours)]
        demands = []
        for ts in timestamps:
            hour = ts.hour
            if 6 <= hour <= 9:
                base_demand = 5.0
            elif 18 <= hour <= 22:
                base_demand = 8.0
            else:
                base_demand = 1.0
            noise = np.random.normal(0, 0.5)
            demand = max(0, base_demand + noise)
            demands.append(demand)
        return pd.DataFrame({'timestamp': timestamps, 'demand': demands})


def fetch_data(days: int = 7) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    获取电价和充电需求数据

    Args:
        days: 获取数据的天数

    Returns:
        Tuple[pd.DataFrame, pd.DataFrame]: (电价数据, 充电需求数据)
    """
    fetcher = DataFetcher(days=days)
    prices_df  = fetcher.generate_mock_electricity_prices()
    demands_df = fetcher.generate_mock_charging_demand()
    return prices_df, demands_df
