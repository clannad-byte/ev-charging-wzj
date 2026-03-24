#!/bin/bash
# =============================================================
# Hyperledger Fabric 网络部署脚本
# 适用于 Ubuntu 20.04/22.04
# 电动车智能充电助手 - 区块链碳积分模块
# 在 Ubuntu 机器上执行: bash deploy_fabric.sh
# =============================================================
set -e
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
log()  { echo -e "${GREEN}[INFO]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
err()  { echo -e "${RED}[ERR]${NC}  $1"; exit 1; }

FABRIC_VERSION="2.5.4"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
NETWORK_DIR="$PROJECT_DIR/fabric/network"
CC_DIR="$PROJECT_DIR/fabric/chaincode/charging"
BIN_DIR="$HOME/fabric-bin"
mkdir -p "$NETWORK_DIR"/{crypto-config,channel-artifacts} "$BIN_DIR"

# ── 1. 检查依赖 ──
log "检查系统依赖..."
for cmd in docker docker-compose go curl; do
    command -v $cmd &>/dev/null || err "$cmd 未安装"
done
log "依赖检查通过"

# ── 2. 下载 Fabric 二进制 ──
if [ ! -f "$BIN_DIR/peer" ]; then
    log "下载 Fabric $FABRIC_VERSION 二进制..."
    curl -sSL https://github.com/hyperledger/fabric/releases/download/v${FABRIC_VERSION}/hyperledger-fabric-linux-amd64-${FABRIC_VERSION}.tar.gz \
        | tar -xz -C "$BIN_DIR" --strip-components=1
    log "Fabric 二进制安装完成"
fi
export PATH="$BIN_DIR:$PATH"

# ── 3. 拉取 Docker 镜像 ──
log "拉取 Fabric Docker 镜像..."
for img in peer orderer tools ccenv; do
    docker pull hyperledger/fabric-${img}:${FABRIC_VERSION} || warn "${img} 镜像拉取失败"
done
docker pull couchdb:3.3.2 || warn "CouchDB 镜像拉取失败"

# ── 4. 生成网络配置文件 ──
log "生成 crypto-config.yaml..."
cat > "$NETWORK_DIR/crypto-config.yaml" <<'CRYPTOEOF'
OrdererOrgs:
  - Name: Orderer
    Domain: example.com
    Specs:
      - Hostname: orderer
PeerOrgs:
  - Name: Org1
    Domain: org1.example.com
    Template:
      Count: 1
    Users:
      Count: 1
CRYPTOEOF

log "生成 configtx.yaml..."
cat > "$NETWORK_DIR/configtx.yaml" <<'CONFIGEOF'
Organizations:
  - &OrdererOrg
    Name: OrdererOrg
    ID: OrdererMSP
    MSPDir: crypto-config/ordererOrganizations/example.com/msp
    Policies:
      Readers: {Type: Signature, Rule: "OR('OrdererMSP.member')"}
      Writers: {Type: Signature, Rule: "OR('OrdererMSP.member')"}
      Admins:  {Type: Signature, Rule: "OR('OrdererMSP.admin')"}
  - &Org1
    Name: Org1MSP
    ID: Org1MSP
    MSPDir: crypto-config/peerOrganizations/org1.example.com/msp
    Policies:
      Readers: {Type: Signature, Rule: "OR('Org1MSP.admin','Org1MSP.peer','Org1MSP.client')"}
      Writers: {Type: Signature, Rule: "OR('Org1MSP.admin','Org1MSP.client')"}
      Admins:  {Type: Signature, Rule: "OR('Org1MSP.admin')"}
    AnchorPeers:
      - Host: peer0.org1.example.com
        Port: 7051
Capabilities:
  Channel: &ChannelCapabilities
    V2_0: true
  Orderer: &OrdererCapabilities
    V2_0: true
  Application: &ApplicationCapabilities
    V2_5: true
Application: &ApplicationDefaults
  Organizations:
  Policies:
    Readers: {Type: ImplicitMeta, Rule: "ANY Readers"}
    Writers: {Type: ImplicitMeta, Rule: "ANY Writers"}
    Admins:  {Type: ImplicitMeta, Rule: "MAJORITY Admins"}
    LifecycleEndorsement: {Type: ImplicitMeta, Rule: "MAJORITY Endorsement"}
    Endorsement: {Type: ImplicitMeta, Rule: "MAJORITY Endorsement"}
  Capabilities:
    <<: *ApplicationCapabilities
Orderer: &OrdererDefaults
  OrdererType: etcdraft
  Addresses:
    - orderer.example.com:7050
  EtcdRaft:
    Consenters:
      - Host: orderer.example.com
        Port: 7050
        ClientTLSCert: crypto-config/ordererOrganizations/example.com/orderers/orderer.example.com/tls/server.crt
        ServerTLSCert: crypto-config/ordererOrganizations/example.com/orderers/orderer.example.com/tls/server.crt
  BatchTimeout: 2s
  BatchSize:
    MaxMessageCount: 10
    AbsoluteMaxBytes: 99 MB
    PreferredMaxBytes: 512 KB
  Organizations:
  Policies:
    Readers: {Type: ImplicitMeta, Rule: "ANY Readers"}
    Writers: {Type: ImplicitMeta, Rule: "ANY Writers"}
    Admins:  {Type: ImplicitMeta, Rule: "MAJORITY Admins"}
    BlockValidation: {Type: ImplicitMeta, Rule: "ANY Writers"}
  Capabilities:
    <<: *OrdererCapabilities
Channel: &ChannelDefaults
  Policies:
    Readers: {Type: ImplicitMeta, Rule: "ANY Readers"}
    Writers: {Type: ImplicitMeta, Rule: "ANY Writers"}
    Admins:  {Type: ImplicitMeta, Rule: "MAJORITY Admins"}
  Capabilities:
    <<: *ChannelCapabilities
Profiles:
  SingleOrgOrdererGenesis:
    <<: *ChannelDefaults
    Orderer:
      <<: *OrdererDefaults
      Organizations: [*OrdererOrg]
    Consortiums:
      SampleConsortium:
        Organizations: [*Org1]
  SingleOrgChannel:
    Consortium: SampleConsortium
    <<: *ChannelDefaults
    Application:
      <<: *ApplicationDefaults
      Organizations: [*Org1]
CONFIGEOF

# ── 5. 生成证书和创世块 ──
log "生成 MSP 证书..."
cd "$NETWORK_DIR"
cryptogen generate --config=./crypto-config.yaml --output=./crypto-config
export FABRIC_CFG_PATH="$NETWORK_DIR"
log "生成创世块..."
configtxgen -profile SingleOrgOrdererGenesis -channelID system-channel -outputBlock ./channel-artifacts/genesis.block
log "生成通道配置..."
configtxgen -profile SingleOrgChannel -outputCreateChannelTx ./channel-artifacts/chargingchannel.tx -channelID chargingchannel

# ── 6. 生成 docker-compose.yaml ──
log "生成 Docker Compose 配置..."
cat > "$NETWORK_DIR/docker-compose.yaml" << DCEOF
version: '3.7'
networks:
  charging-net:
services:
  orderer.example.com:
    image: hyperledger/fabric-orderer:2.5.4
    environment:
      - FABRIC_LOGGING_SPEC=INFO
      - ORDERER_GENERAL_LISTENADDRESS=0.0.0.0
      - ORDERER_GENERAL_LISTENPORT=7050
      - ORDERER_GENERAL_GENESISMETHOD=file
      - ORDERER_GENERAL_GENESISFILE=/var/hyperledger/orderer/orderer.genesis.block
      - ORDERER_GENERAL_LOCALMSPID=OrdererMSP
      - ORDERER_GENERAL_LOCALMSPDIR=/var/hyperledger/orderer/msp
      - ORDERER_GENERAL_TLS_ENABLED=true
      - ORDERER_GENERAL_TLS_PRIVATEKEY=/var/hyperledger/orderer/tls/server.key
      - ORDERER_GENERAL_TLS_CERTIFICATE=/var/hyperledger/orderer/tls/server.crt
      - ORDERER_GENERAL_TLS_ROOTCAS=[/var/hyperledger/orderer/tls/ca.crt]
      - ORDERER_GENERAL_CLUSTER_CLIENTCERTIFICATE=/var/hyperledger/orderer/tls/server.crt
      - ORDERER_GENERAL_CLUSTER_CLIENTPRIVATEKEY=/var/hyperledger/orderer/tls/server.key
      - ORDERER_GENERAL_CLUSTER_ROOTCAS=[/var/hyperledger/orderer/tls/ca.crt]
    volumes:
      - ./channel-artifacts/genesis.block:/var/hyperledger/orderer/orderer.genesis.block
      - ./crypto-config/ordererOrganizations/example.com/orderers/orderer.example.com/msp:/var/hyperledger/orderer/msp
      - ./crypto-config/ordererOrganizations/example.com/orderers/orderer.example.com/tls:/var/hyperledger/orderer/tls
    ports: ["7050:7050"]
    networks: [charging-net]
  peer0.org1.example.com:
    image: hyperledger/fabric-peer:2.5.4
    environment:
      - CORE_VM_ENDPOINT=unix:///host/var/run/docker.sock
      - FABRIC_LOGGING_SPEC=INFO
      - CORE_PEER_TLS_ENABLED=true
      - CORE_PEER_ID=peer0.org1.example.com
      - CORE_PEER_ADDRESS=peer0.org1.example.com:7051
      - CORE_PEER_LISTENADDRESS=0.0.0.0:7051
      - CORE_PEER_LOCALMSPID=Org1MSP
      - CORE_PEER_TLS_CERT_FILE=/etc/hyperledger/fabric/tls/server.crt
      - CORE_PEER_TLS_KEY_FILE=/etc/hyperledger/fabric/tls/server.key
      - CORE_PEER_TLS_ROOTCERT_FILE=/etc/hyperledger/fabric/tls/ca.crt
      - CORE_LEDGER_STATE_STATEDATABASE=CouchDB
      - CORE_LEDGER_STATE_COUCHDBCONFIG_COUCHDBADDRESS=couchdb0:5984
      - CORE_LEDGER_STATE_COUCHDBCONFIG_USERNAME=admin
      - CORE_LEDGER_STATE_COUCHDBCONFIG_PASSWORD=adminpw
    depends_on: [couchdb0]
    volumes:
      - /var/run/:/host/var/run/
      - ./crypto-config/peerOrganizations/org1.example.com/peers/peer0.org1.example.com/msp:/etc/hyperledger/fabric/msp
      - ./crypto-config/peerOrganizations/org1.example.com/peers/peer0.org1.example.com/tls:/etc/hyperledger/fabric/tls
    ports: ["7051:7051"]
    networks: [charging-net]
  couchdb0:
    image: couchdb:3.3.2
    environment:
      - COUCHDB_USER=admin
      - COUCHDB_PASSWORD=adminpw
    ports: ["5984:5984"]
    networks: [charging-net]
DCEOF

# ── 7. 编译链码 ──
log "编译 Go 链码..."
cd "$CC_DIR"
go mod tidy && go build -o /tmp/charging_test . && rm -f /tmp/charging_test && log "链码编译成功" || err "链码编译失败"

# ── 8. 启动网络 ──
log "启动 Fabric 网络..."
cd "$NETWORK_DIR"
docker-compose up -d
sleep 8
log "容器状态:"
docker ps --format "table {{.Names}}	{{.Status}}"

# ── 9. 安装 Python SDK ──
log "安装 Python Fabric SDK..."
pip3 install hfc==0.9.0 grpcio==1.46.0 2>/dev/null && log "hfc 安装成功" || warn "hfc 安装失败，将使用 Mock 模式"

UBUNTU_IP=$(hostname -I | awk '{print $1}')
log "========================================"
log "Fabric 网络部署完成！"
log "  Orderer:  orderer.example.com:7050"
log "  Peer0:    peer0.org1.example.com:7051"
log "  CouchDB:  http://${UBUNTU_IP}:5984/_utils"
log "  Channel:  chargingchannel (待手动创建)"
log "========================================"
log "在 Windows 端 src/blockchain.py 顶部设置:"
log "  FABRIC_HOST = '${UBUNTU_IP}'  # Ubuntu 机器 IP"
log "  FABRIC_PORT = 7051"
log "========================================"
