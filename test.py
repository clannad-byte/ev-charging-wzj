# -*- coding: utf-8 -*-
"""
快速测试脚本 - 验证所有模块是否正常工作
"""

import sys
import os

sys.stdout.reconfigure(encoding='utf-8')

# 添加 src 目录到路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

print("=" * 50)
print("电动车充电优化系统 - 模块测试")
print("=" * 50)

# 测试 1: 数据获取模块
print("\n[测试 1] 数据获取模块...")
try:
    from src.data_fetcher import fetch_data
    prices_df, demands_df = fetch_data(days=3)
    print("[OK] 数据获取成功")
    print(f"  - 电价数据点: {len(prices_df)}")
    print(f"  - 需求数据点: {len(demands_df)}")
except Exception as e:
    print(f"[FAIL] 数据获取失败: {e}")
    sys.exit(1)

# 测试 2: 价格预测模块
print("\n[测试 2] 价格预测模块...")
try:
    from src.price_model import train_price_model
    print("  正在训练 LSTM 模型（这可能需要一些时间）...")
    predictor = train_price_model(prices_df, epochs=10)
    recent_prices = prices_df['price'].values[-24:]
    future_prices = predictor.predict_multiple_steps(recent_prices, steps=24)
    print("[OK] 价格预测成功")
    print(f"  - 预测的未来 24 小时平均电价: {future_prices.mean():.3f} 元")
except Exception as e:
    print(f"[FAIL] 价格预测失败: {e}")
    sys.exit(1)

# 测试 3: 充电优化模块
print("\n[测试 3] 充电优化模块...")
try:
    from src.optimizer import optimize_charging
    prices = prices_df['price'].values
    demands = demands_df['demand'].values
    results, optimizer = optimize_charging(prices, demands)
    print("[OK] 充电优化成功")
    print(f"  - 总成本: {results['total_cost']:.2f} 元")
    print(f"  - 总充电量: {results['total_energy']:.2f} kWh")
    print(f"  - 求解状态: {results['status']}")
except Exception as e:
    print(f"[FAIL] 充电优化失败: {e}")
    sys.exit(1)

print("\n" + "=" * 50)
print("[全部通过] 所有模块测试通过！")
print("=" * 50)
print("\n运行以下命令启动应用:")
print("  .\\venv\\Scripts\\python.exe -m streamlit run app.py")
