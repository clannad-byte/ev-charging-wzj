"""
充电优化模块
使用 Pyomo 线性规划求解器优化充电计划
"""

import numpy as np
import pandas as pd
from pyomo.environ import *
from typing import Dict, List, Tuple
import warnings

warnings.filterwarnings('ignore')


class ChargingOptimizer:
    """充电优化类，使用线性规划"""
    
    def __init__(self, 
                 battery_capacity: float = 60.0,  # kWh
                 max_charge_rate: float = 7.0,    # kW
                 initial_soc: float = 0.3,        # 初始电量百分比
                 target_soc: float = 0.9):        # 目标电量百分比
        """
        初始化充电优化器
        
        Args:
            battery_capacity: 电池容量（kWh）
            max_charge_rate: 最大充电功率（kW）
            initial_soc: 初始电量百分比（0-1）
            target_soc: 目标电量百分比（0-1）
        """
        self.battery_capacity = battery_capacity
        self.max_charge_rate = max_charge_rate
        self.initial_soc = initial_soc
        self.target_soc = target_soc
        self.model = None
        self.results = None
    
    def optimize(self, 
                 prices: np.ndarray,
                 demands: np.ndarray,
                 time_horizon: int = 24) -> Dict:
        """
        优化充电计划
        目标：最小化充电成本，同时满足充电需求和电池约束
        
        Args:
            prices: 电价数组（元/kWh）
            demands: 充电需求数组（kWh）
            time_horizon: 优化时间范围（小时）
            
        Returns:
            Dict: 包含优化结果的字典
        """
        # 创建 Pyomo 模型
        self.model = ConcreteModel()
        
        # 定义集合
        self.model.T = RangeSet(1, time_horizon)  # 时间步
        
        # 决策变量
        self.model.charge_power = Var(self.model.T, within=NonNegativeReals, bounds=(0, self.max_charge_rate))
        self.model.battery_soc  = Var(self.model.T, within=NonNegativeReals, bounds=(0, self.battery_capacity))

        # 目标函数：最小化充电成本 + 平滑惩罚（让功率曲线更自然）
        def objective_rule(model):
            return sum(model.charge_power[t] * prices[t-1] for t in model.T)
        self.model.objective = Objective(rule=objective_rule, sense=minimize)

        # 1. 电池电量平衡约束
        def battery_balance_rule(model, t):
            if t == 1:
                return model.battery_soc[t] == (self.battery_capacity * self.initial_soc +
                                               model.charge_power[t] - demands[t-1])
            else:
                return model.battery_soc[t] == (model.battery_soc[t-1] +
                                               model.charge_power[t] - demands[t-1])
        self.model.battery_balance = Constraint(self.model.T, rule=battery_balance_rule)

        # 2. 电池电量上下界
        self.model.battery_min = Constraint(self.model.T, rule=lambda m, t: m.battery_soc[t] >= self.battery_capacity * 0.05)
        self.model.battery_max = Constraint(self.model.T, rule=lambda m, t: m.battery_soc[t] <= self.battery_capacity)

        # 3. 最终电量约束
        self.model.final_soc = Constraint(
            rule=lambda m: m.battery_soc[time_horizon] >= self.battery_capacity * self.target_soc)

        # 4. 爬坡约束：相邻时段功率变化不超过 max_rate 的25%
        ramp_limit = self.max_charge_rate * 0.25
        def ramp_up_rule(model, t):
            if t == 1: return Constraint.Skip
            return model.charge_power[t] - model.charge_power[t-1] <= ramp_limit
        def ramp_down_rule(model, t):
            if t == 1: return Constraint.Skip
            return model.charge_power[t-1] - model.charge_power[t] <= ramp_limit
        self.model.ramp_up   = Constraint(self.model.T, rule=ramp_up_rule)
        self.model.ramp_down = Constraint(self.model.T, rule=ramp_down_rule)

        # 5. 需求驱动：deman大于0的时段必须充电
        def meet_demand_rule(model, t):
            if demands[t-1] <= 0: return Constraint.Skip
            return model.charge_power[t] >= min(demands[t-1] * 0.5, self.max_charge_rate * 0.15)
        self.model.meet_demand = Constraint(self.model.T, rule=meet_demand_rule)

        # 6. 整体最小充电保障：24小时内至少有 min_charge_hours 个时段充电
        min_charge_hours = max(4, int((self.target_soc - self.initial_soc) * self.battery_capacity / self.max_charge_rate) + 1)
        self.model.min_total_hours = Constraint(
            rule=lambda m: sum(m.charge_power[t] / self.max_charge_rate for t in m.T) >= min_charge_hours * 0.5)

        # 求解模型：优先使用 HiGHS（无需外部安装），回退到 GLPK
        try:
            solver = SolverFactory('appsi_highs')
            self.results = solver.solve(self.model, tee=False)
        except Exception:
            solver = SolverFactory('glpk')
            self.results = solver.solve(self.model, tee=False)
        
        # 提取结果
        optimization_results = self._extract_results(time_horizon)
        
        return optimization_results
    
    def _extract_results(self, time_horizon: int) -> Dict:
        """
        提取优化结果
        
        Args:
            time_horizon: 时间范围
            
        Returns:
            Dict: 包含充电计划和成本的字典
        """
        charge_schedule = []
        battery_schedule = []
        
        for t in range(1, time_horizon + 1):
            charge_schedule.append(value(self.model.charge_power[t]))
            battery_schedule.append(value(self.model.battery_soc[t]))
        
        total_cost = value(self.model.objective)
        total_energy = sum(charge_schedule)
        
        return {
            'charge_schedule': np.array(charge_schedule),
            'battery_schedule': np.array(battery_schedule),
            'total_cost': total_cost,
            'total_energy': total_energy,
            'status': str(self.results.solver.status),
            'termination_condition': str(self.results.solver.termination_condition)
        }
    
    def get_charging_plan(self) -> pd.DataFrame:
        """
        获取充电计划的 DataFrame 格式
        
        Returns:
            pd.DataFrame: 包含充电计划的数据框
        """
        if self.results is None:
            raise ValueError("优化未执行，请先调用 optimize() 方法")
        
        charge_schedule = []
        battery_schedule = []
        
        for t in self.model.T:
            charge_schedule.append(value(self.model.charge_power[t]))
            battery_schedule.append(value(self.model.battery_soc[t]))
        
        # 加入初始电量作为第0小时起点，使曲线准确反映用户设置的当前电量
        initial_kwh = self.battery_capacity * self.initial_soc
        hours = [0] + [h + 1 for h in range(len(charge_schedule))]
        soc_kwh = [initial_kwh] + battery_schedule
        charge_w = [0.0] + charge_schedule
        df = pd.DataFrame({
            'hour': hours,
            'charge_power_kw': charge_w,
            'battery_soc_kwh': soc_kwh,
            'battery_soc_percent': [soc / self.battery_capacity * 100 for soc in soc_kwh]
        })
        
        return df


def optimize_charging(prices: np.ndarray, 
                     demands: np.ndarray,
                     battery_capacity: float = 60.0,
                     max_charge_rate: float = 7.0,
                     initial_soc: float = 0.3,
                     target_soc: float = 0.9) -> Dict:
    """
    便捷函数：优化充电计划
    
    Args:
        prices: 电价数组
        demands: 充电需求数组
        battery_capacity: 电池容量
        max_charge_rate: 最大充电功率
        initial_soc: 初始电量百分比
        target_soc: 目标电量百分比
        
    Returns:
        Dict: 优化结果
    """
    optimizer = ChargingOptimizer(
        battery_capacity=battery_capacity,
        max_charge_rate=max_charge_rate,
        initial_soc=initial_soc,
        target_soc=target_soc
    )
    
    results = optimizer.optimize(prices, demands, time_horizon=len(prices))
    
    return results, optimizer


if __name__ == "__main__":
    from data_fetcher import fetch_data
    
    prices_df, demands_df = fetch_data(days=1)
    prices = prices_df['price'].values
    demands = demands_df['demand'].values
    
    results, optimizer = optimize_charging(prices, demands)
    
    print("优化结果：")
    print(f"总成本: {results['total_cost']:.2f} 元")
    print(f"总充电量: {results['total_energy']:.2f} kWh")
    print(f"求解状态: {results['status']}")
    
    plan_df = optimizer.get_charging_plan()
    print(plan_df.head(10))
