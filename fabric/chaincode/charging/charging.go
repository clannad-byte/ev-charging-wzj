package main

import (
	"encoding/json"
	"fmt"
	"math"
	"strconv"
	"time"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

// ─────────────────────────────────────────────
// 数据结构
// ─────────────────────────────────────────────

// ChargingRecord 单次充电记录
type ChargingRecord struct {
	RecordID        string  `json:"record_id"`         // 唯一ID
	UserID          string  `json:"user_id"`            // 用户/车辆ID
	Timestamp       string  `json:"timestamp"`          // 充电时间
	InitialSOC      float64 `json:"initial_soc"`        // 充电前电量%
	TargetSOC       float64 `json:"target_soc"`         // 目标电量%
	BatteryCapacity float64 `json:"battery_capacity"`   // 电池容量kWh
	NeedKwh         float64 `json:"need_kwh"`           // 实际需充电量kWh
	SmartCost       float64 `json:"smart_cost"`         // 智能充电费用元
	NaiveCost       float64 `json:"naive_cost"`         // 普通充电费用元
	Saving          float64 `json:"saving"`             // 节省金额元
	SavingPct       float64 `json:"saving_pct"`         // 节省比例%
	CarbonReduced   float64 `json:"carbon_reduced_kg"`  // 减少碳排放kg
	CarbonCredits   float64 `json:"carbon_credits"`     // 获得碳积分
	PeakShifted     float64 `json:"peak_shifted_kwh"`   // 从高峰转移到低谷的电量kWh
	DocType         string  `json:"doc_type"`           // 固定值 "ChargingRecord"
}

// CarbonAccount 用户碳积分账户
type CarbonAccount struct {
	UserID        string  `json:"user_id"`
	TotalCredits  float64 `json:"total_credits"`      // 累计碳积分
	TotalSaving   float64 `json:"total_saving"`       // 累计节省费用元
	TotalCarbon   float64 `json:"total_carbon_kg"`    // 累计减排kg
	ChargeCount   int     `json:"charge_count"`       // 充电次数
	LastUpdated   string  `json:"last_updated"`
	DocType       string  `json:"doc_type"`
}

// ─────────────────────────────────────────────
// 常量
// ─────────────────────────────────────────────
const (
	// 国家电网碳排放因子 kgCO2/kWh
	CarbonFactor = 0.5839
	// 碳积分兑换比例：每减少1kgCO2 = 10积分
	CreditPerKg = 10.0
)

// ─────────────────────────────────────────────
// 链码合约
// ─────────────────────────────────────────────

type ChargingContract struct {
	contractapi.Contract
}

// InitLedger 初始化账本
func (c *ChargingContract) InitLedger(ctx contractapi.TransactionContextInterface) error {
	fmt.Println("[ChargingContract] Ledger initialized")
	return nil
}

// RecordCharging 记录一次充电行为并计算碳积分
func (c *ChargingContract) RecordCharging(
	ctx contractapi.TransactionContextInterface,
	userID string,
	initialSOC float64,
	targetSOC float64,
	batteryCapacity float64,
	needKwh float64,
	smartCost float64,
	naiveCost float64,
	peakShiftedKwh float64,
) (*ChargingRecord, error) {

	// 计算节省
	saving := naiveCost - smartCost
	savingPct := 0.0
	if naiveCost > 0 {
		savingPct = saving / naiveCost * 100
	}

	// 碳减排 = 从高峰转移到低谷的电量 × 碳因子 × 峰谷发电差异系数(0.3)
	// 峰时多用燃煤，谷时多用新能源，差异约30%
	carbonReduced := peakShiftedKwh * CarbonFactor * 0.3
	carbonCredits := math.Round(carbonReduced * CreditPerKg)

	// 生成记录ID
	txID := ctx.GetStub().GetTxID()
	timestamp := time.Now().Format("2006-01-02 15:04:05")
	recordID := fmt.Sprintf("%s_%s", userID, txID[:8])

	record := &ChargingRecord{
		RecordID:        recordID,
		UserID:          userID,
		Timestamp:       timestamp,
		InitialSOC:      initialSOC,
		TargetSOC:       targetSOC,
		BatteryCapacity: batteryCapacity,
		NeedKwh:         needKwh,
		SmartCost:       smartCost,
		NaiveCost:       naiveCost,
		Saving:          saving,
		SavingPct:       savingPct,
		CarbonReduced:   carbonReduced,
		CarbonCredits:   carbonCredits,
		PeakShifted:     peakShiftedKwh,
		DocType:         "ChargingRecord",
	}

	// 写入链上
	recordJSON, err := json.Marshal(record)
	if err != nil {
		return nil, fmt.Errorf("序列化失败: %v", err)
	}
	err = ctx.GetStub().PutState(recordID, recordJSON)
	if err != nil {
		return nil, fmt.Errorf("写入链上失败: %v", err)
	}

	// 更新用户碳积分账户
	err = c.updateCarbonAccount(ctx, userID, saving, carbonReduced, carbonCredits)
	if err != nil {
		return nil, err
	}

	fmt.Printf("[上链] 用户%s 充电记录已写入 | 节省:¥%.2f | 减排:%.3fkg | 积分:%.0f\n",
		userID, saving, carbonReduced, carbonCredits)
	return record, nil
}

// updateCarbonAccount 更新用户碳积分账户
func (c *ChargingContract) updateCarbonAccount(
	ctx contractapi.TransactionContextInterface,
	userID string,
	saving, carbonReduced, carbonCredits float64,
) error {
	accountKey := "ACCOUNT_" + userID
	existing, err := ctx.GetStub().GetState(accountKey)

	var account CarbonAccount
	if err != nil || existing == nil {
		account = CarbonAccount{
			UserID:  userID,
			DocType: "CarbonAccount",
		}
	} else {
		if err := json.Unmarshal(existing, &account); err != nil {
			return err
		}
	}

	account.TotalCredits += carbonCredits
	account.TotalSaving += saving
	account.TotalCarbon += carbonReduced
	account.ChargeCount++
	account.LastUpdated = time.Now().Format("2006-01-02 15:04:05")

	accountJSON, _ := json.Marshal(account)
	return ctx.GetStub().PutState(accountKey, accountJSON)
}

// GetRecord 查询单条充电记录
func (c *ChargingContract) GetRecord(
	ctx contractapi.TransactionContextInterface,
	recordID string,
) (*ChargingRecord, error) {
	data, err := ctx.GetStub().GetState(recordID)
	if err != nil || data == nil {
		return nil, fmt.Errorf("记录 %s 不存在", recordID)
	}
	var record ChargingRecord
	json.Unmarshal(data, &record)
	return &record, nil
}

// GetCarbonAccount 查询用户碳积分账户
func (c *ChargingContract) GetCarbonAccount(
	ctx contractapi.TransactionContextInterface,
	userID string,
) (*CarbonAccount, error) {
	data, err := ctx.GetStub().GetState("ACCOUNT_" + userID)
	if err != nil || data == nil {
		return &CarbonAccount{UserID: userID, DocType: "CarbonAccount"}, nil
	}
	var account CarbonAccount
	json.Unmarshal(data, &account)
	return &account, nil
}

// GetUserHistory 查询用户所有充电记录（富查询，需CouchDB）
func (c *ChargingContract) GetUserHistory(
	ctx contractapi.TransactionContextInterface,
	userID string,
) ([]*ChargingRecord, error) {
	query := fmt.Sprintf(`{"selector":{"doc_type":"ChargingRecord","user_id":"%s"}}`, userID)
	iterator, err := ctx.GetStub().GetQueryResult(query)
	if err != nil {
		return nil, err
	}
	defer iterator.Close()

	var records []*ChargingRecord
	for iterator.HasNext() {
		result, _ := iterator.Next()
		var r ChargingRecord
		json.Unmarshal(result.Value, &r)
		records = append(records, &r)
	}
	return records, nil
}

// GetNetworkStats 查询全网节能统计（供监管机构使用）
func (c *ChargingContract) GetNetworkStats(
	ctx contractapi.TransactionContextInterface,
) (string, error) {
	query := `{"selector":{"doc_type":"CarbonAccount"}}`
	iterator, err := ctx.GetStub().GetQueryResult(query)
	if err != nil {
		return "", err
	}
	defer iterator.Close()

	totalUsers := 0
	totalCarbon := 0.0
	totalSaving := 0.0
	totalCredits := 0.0

	for iterator.HasNext() {
		result, _ := iterator.Next()
		var a CarbonAccount
		json.Unmarshal(result.Value, &a)
		totalUsers++
		totalCarbon += a.TotalCarbon
		totalSaving += a.TotalSaving
		totalCredits += a.TotalCredits
	}

	stats := map[string]interface{}{
		"total_users":       totalUsers,
		"total_carbon_kg":  totalCarbon,
		"total_saving_yuan": totalSaving,
		"total_credits":    totalCredits,
		"co2_equivalent_trees": math.Round(totalCarbon / 18.3), // 每棵树年吸收约18.3kgCO2
	}
	out, _ := json.Marshal(stats)
	return string(out), nil
}

// ─────────────────────────────────────────────
// main
// ─────────────────────────────────────────────
func main() {
	cc, err := contractapi.NewChaincode(&ChargingContract{})
	if err != nil {
		panic(fmt.Sprintf("创建链码失败: %v", err))
	}
	if err := cc.Start(); err != nil {
		panic(fmt.Sprintf("启动链码失败: %v", err))
	}
}

// 确保 strconv 被使用
var _ = strconv.Itoa
