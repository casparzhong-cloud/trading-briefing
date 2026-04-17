#!/bin/bash
# trading-briefing 一键安装脚本
set -e

SKILL_DIR="${HOME}/.workbuddy/skills/trading-briefing"
CONFIG_DIR="${HOME}/.config/trading-briefing"
SECRETS_DIR="${HOME}/.workbuddy/secrets"

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  trading-briefing 安装向导"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# 1. Python 版本检查
echo ""
echo "🔍 [1/5] 检查 Python..."
if ! command -v python3 &> /dev/null; then
  echo "❌ 未检测到 python3，请先安装 Python 3.10+"
  exit 1
fi
PY_VER=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo "   ✓ Python $PY_VER"

if python3 -c "import sys; exit(0 if sys.version_info >= (3, 10) else 1)"; then
  echo "   ✓ 版本符合要求 (>= 3.10)"
else
  echo "   ⚠️ 版本偏低（建议 3.10+）"
fi

# 2. 安装依赖
echo ""
echo "📦 [2/5] 安装依赖包..."

REQUIRED_PKGS=(
  "akshare"
  "futu-api"
  "google-api-python-client"
  "google-auth-oauthlib"
  "google-auth-httplib2"
  "cos-python-sdk-v5"
  "pywencai"
  "pyyaml"
  "pandas"
)

echo "   将安装: ${REQUIRED_PKGS[*]}"
read -p "   继续? (y/N): " confirm
if [[ "$confirm" == "y" || "$confirm" == "Y" ]]; then
  pip install -q "${REQUIRED_PKGS[@]}" && echo "   ✓ 依赖安装完成"
else
  echo "   ⏭️ 跳过依赖安装"
fi

# 3. 创建配置目录
echo ""
echo "📁 [3/5] 创建配置目录..."
mkdir -p "$CONFIG_DIR" "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"

if [ -f "$CONFIG_DIR/config.yaml" ]; then
  echo "   ⚠️ $CONFIG_DIR/config.yaml 已存在，不覆盖"
else
  cp "$SKILL_DIR/config/config.example.yaml" "$CONFIG_DIR/config.yaml"
  echo "   ✓ 已创建 $CONFIG_DIR/config.yaml"
fi

# 4. 验证 broker 插件
echo ""
echo "🔌 [4/5] 验证 broker 插件（manual 模式）..."
cd "$SKILL_DIR/brokers"
python3 broker_interface.py > /tmp/broker_test.log 2>&1 && echo "   ✓ broker_interface 可用" || echo "   ⚠️ 测试失败，详见 /tmp/broker_test.log"

# 5. 显示 TODO
echo ""
echo "📋 [5/5] 下一步 TODO"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "1️⃣  编辑配置："
echo "   vim $CONFIG_DIR/config.yaml"
echo ""
echo "2️⃣  配置持仓（二选一）："
echo "   a) 【推荐】装富途 OpenD（支持实时持仓）"
echo "      https://www.futunn.com/download/OpenAPI"
echo "   b) 在 config.yaml 的 broker.type=manual 里填持仓列表"
echo ""
echo "3️⃣  【可选】接 IMA 知识库："
echo "   访问 https://ima.qq.com/agent-interface 获取 Client ID + API Key"
echo "   mkdir -p ~/.config/ima"
echo "   echo 'YOUR_ID'  > ~/.config/ima/client_id"
echo "   echo 'YOUR_KEY' > ~/.config/ima/api_key"
echo ""
echo "4️⃣  【可选】接 YouTube（订阅博主视频）："
echo "   参考 references/youtube_setup.md"
echo ""
echo "5️⃣  第一次跑："
echo "   cd $SKILL_DIR/scripts"
echo "   python3 daily_pipeline.py --mode=asia_close"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "✅ 安装完成！"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
