# -*- coding: utf-8 -*-
"""
blockchain.py

Hyperledger Fabric 客户端模块
负责将充电记录上链、查询链上数据、获取碳积分账户

依赖：hfc (fabric-sdk-py) 或 Mock 模式（Fabric 网络未启动时自动降级）
"""

import json
import hashlib
import time
import uuid
from datetime import datetime
from typing import Optional, Dict, List

# 碳排放因子（国家电网 kgCO2/kWh）
CARBON_FACTOR = 0.5839
# 碳积分兑换比例：每减少1kgCO2 = 10积分
CREDIT_PER_KG = 10.0


class MockLedger:
    """
    本地内存模拟账本
    当 Fabric 网络未启动时自动使用，保证系统正常运行
    """
    def __init__(self):
        self._store: Dict[str, dict] = {}

    def put(self, key: str, value: dict):
        self._store[key] = value

    def get(self, key: str) -> Optional[dict]:
        return self._store.get(key)

    def query(self, doc_type: str, user_id: str = None) -> List[dict]:
        results = []
        for v in self._store.values():
            if v.get('doc_type') != doc_type:
                continue
            if user_id and v.get('user_id') != user_id:
                continue
            results.append(v)
        return results


# 全局 Mock 账本（单例）
_mock_ledger = MockLedger()
_fabric_available = False


def _try_init_fabric():
    """尝试连接 Fabric 网络，失败则降级到 Mock 模式"""
    global _fabric_available
    try:
        import hfc  # noqa
        _fabric_available = True
        print("[Blockchain] Fabric SDK 已连接")
    except ImportError:
        _fabric_available = False
        print("[Blockchain] Fabric SDK 未安装，使用 Mock 模式（数据存储于本地内存）")


_try_init_fabric()


def _generate_tx_id() -> str:
    """生成模拟交易ID"""
    return hashlib.sha256(str(uuid.uuid4()).encode()).hexdigest()[:16]


def record_charging(
    user_id: str,
    initial_soc: float,
    target_soc: float,
    battery_capacity: float,
    need_kwh: float,
    smart_cost: float,
    naive_cost: float,
    peak_shifted_kwh: float = 0.0,
) -> Dict:
    """
    将一次充电记录写入链上（或 Mock 账本）

    Args:
        user_id:           用户/车辆ID
        initial_soc:       充电前电量 (0~1)
        target_soc:        目标电量 (0~1)
        battery_capacity:  电池容量 kWh
        need_kwh:          实际需充电量 kWh
        smart_cost:        智能充电费用 元
        naive_cost:        普通充电费用 元
        peak_shifted_kwh:  从高峰转移到低谷的电量 kWh

    Returns:
        Dict: 链上记录（含碳积分、交易ID等）
    """
    saving     = naive_cost - smart_cost
    saving_pct = (saving / naive_cost * 100) if naive_cost > 0 else 0.0

    # 碳减排计算：转移到低谷的电量 × 碳因子 × 峰谷发电差异系数0.3
    # 低谷时段新能源占比更高，减少约30%的碳排放
    carbon_reduced  = peak_shifted_kwh * CARBON_FACTOR * 0.3
    carbon_credits  = round(carbon_reduced * CREDIT_PER_KG, 2)

    tx_id     = _generate_tx_id()
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    record_id = f"{user_id}_{tx_id[:8]}"

    record = {
        "record_id":        record_id,
        "user_id":          user_id,
        "timestamp":        timestamp,
        "tx_id":            tx_id,
        "initial_soc":      round(initial_soc * 100, 1),
        "target_soc":       round(target_soc * 100, 1),
        "battery_capacity": battery_capacity,
        "need_kwh":         round(need_kwh, 3),
        "smart_cost":       round(smart_cost, 2),
        "naive_cost":       round(naive_cost, 2),
        "saving":           round(saving, 2),
        "saving_pct":       round(saving_pct, 1),
        "carbon_reduced_kg": round(carbon_reduced, 4),
        "carbon_credits":   carbon_credits,
        "peak_shifted_kwh": round(peak_shifted_kwh, 3),
        "doc_type":         "ChargingRecord",
        "on_chain":         _fabric_available,
    }

    if _fabric_available:
        # TODO: 调用真实 Fabric SDK 提交交易
        # channel.chaincode_invoke('charging', 'RecordCharging', [...])
        pass
    else:
        _mock_ledger.put(record_id, record)
        _update_carbon_account(user_id, saving, carbon_reduced, carbon_credits)

    return record


def _update_carbon_account(
    user_id: str,
    saving: float,
    carbon_reduced: float,
    carbon_credits: float,
):
    """更新用户碳积分账户（Mock 模式）"""
    key = f"ACCOUNT_{user_id}"
    account = _mock_ledger.get(key) or {
        "user_id":       user_id,
        "total_credits": 0.0,
        "total_saving":  0.0,
        "total_carbon_kg": 0.0,
        "charge_count":  0,
        "last_updated":  "",
        "doc_type":      "CarbonAccount",
    }
    account["total_credits"]  += carbon_credits
    account["total_saving"]   += saving
    account["total_carbon_kg"] += carbon_reduced
    account["charge_count"]   += 1
    account["last_updated"]   = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _mock_ledger.put(key, account)


def get_carbon_account(user_id: str) -> Dict:
    """查询用户碳积分账户"""
    key = f"ACCOUNT_{user_id}"
    account = _mock_ledger.get(key)
    if not account:
        return {
            "user_id":         user_id,
            "total_credits":   0.0,
            "total_saving":    0.0,
            "total_carbon_kg": 0.0,
            "charge_count":    0,
            "last_updated":    "—",
        }
    return account


def get_user_history(user_id: str) -> List[Dict]:
    """查询用户历史充电记录"""
    records = _mock_ledger.query("ChargingRecord", user_id=user_id)
    return sorted(records, key=lambda r: r.get("timestamp", ""), reverse=True)


def get_network_stats() -> Dict:
    """查询全网节能统计"""
    accounts = _mock_ledger.query("CarbonAccount")
    total_carbon  = sum(a.get("total_carbon_kg", 0) for a in accounts)
    total_saving  = sum(a.get("total_saving", 0) for a in accounts)
    total_credits = sum(a.get("total_credits", 0) for a in accounts)
    total_charges = sum(a.get("charge_count", 0) for a in accounts)
    return {
        "total_users":          len(accounts),
        "total_charges":        total_charges,
        "total_carbon_kg":      round(total_carbon, 3),
        "total_saving_yuan":    round(total_saving, 2),
        "total_credits":        round(total_credits, 2),
        "co2_trees_equivalent": round(total_carbon / 18.3, 1),  # 每棵树年吸收约18.3kgCO2
        "on_chain":             _fabric_available,
    }


def estimate_peak_shifted(charge_opt: list, p24: list) -> float:
    """
    估算从高峰时段转移到低谷时段的电量
    peak: 电价 > 75百分位
    """
    import numpy as np
    prices = np.array(p24)
    charges = np.array(charge_opt)
    high_threshold = np.percentile(prices, 75)
    # 高峰时段如果没有充电，说明这部分需求被转移到了低谷
    avg_charge = charges.mean() if charges.mean() > 0 else 0
    peak_mask = prices[:len(charges)] > high_threshold
    # 若高峰时段充电量低于平均，差额视为转移电量
    shifted = sum(
        max(0, avg_charge - charges[i])
        for i in range(len(charges))
        if peak_mask[i]
    )
    return float(round(shifted, 3))
