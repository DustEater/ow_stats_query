#!/bin/bash
# ============================================================================
# OW API Server - 启动脚本
# 在项目根目录运行: chmod +x start_api.sh && ./start_api.sh
# ============================================================================

set -e  # 遇到错误立即退出

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=========================================="
echo "  守望先锋数据查询 API 服务启动"
echo "=========================================="

# --- 1. 检查 Python ---
if ! command -v python3 &> /dev/null; then
    echo "[错误] 未找到 python3，请先安装 Python 3.9+"
    exit 1
fi
PY_VER=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
echo "[1/4] Python 版本: $PY_VER"

# --- 2. 创建虚拟环境（如果不存在）---
if [ ! -d ".venv" ]; then
    echo "[2/4] 创建虚拟环境..."
    rm -rf .venv
    python3 -m venv --without-pip .venv
    echo "      ✓ 虚拟环境创建成功"
else
    echo "[2/4] 发现现有虚拟环境"
fi

# 激活虚拟环境
source .venv/bin/activate

# --- 3. 安装/更新依赖 ---
# 使用国内镜像源（清华 TUNA），避免网络超时
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
echo "[3/4] 检查并安装依赖 (镜像源: $PIP_INDEX_URL)..."

# 使用虚拟环境的 Python 来安装 pip 和依赖
if [ ! -f ".venv/bin/pip" ]; then
    echo "      ⚠️ 虚拟环境中无 pip，安装中..."
    .venv/bin/python3 -m pip install --quiet --upgrade pip --index-url "$PIP_INDEX_URL" --trusted-host pypi.tuna.tsinghua.edu.cn
fi

.venv/bin/python3 -m pip install --quiet -r requirements_for_api.txt --index-url "$PIP_INDEX_URL" --trusted-host pypi.tuna.tsinghua.edu.cn

# --- 4. 设置环境变量 ---
if [ -f ".env" ]; then
    echo "[4/4] 加载环境变量 (.env)..."
    export $(cat .env | xargs)
fi

# --- 5. 启动服务 ---
HOST="${OW_SERVER_HOST:-127.0.0.1}"
PORT="${OW_SERVER_PORT:-41888}"
WORKERS="${OW_WORKERS:-2}"

echo "[5/5] 启动 API 服务 (监听 $HOST:$PORT, workers=$WORKERS)"
echo ""
echo "  健康检查:    http://$HOST:$PORT/health"
echo "  指标面板:    http://$HOST:$PORT/metrics"
echo "  Swagger UI:  http://$HOST:$PORT/docs"
echo ""
echo "  提示: 需要携带 Header 'X-API-Key: <你的key>' 访问受保护接口"
echo "  Key 在 api_server/config.yaml 的 server.api_key 配置项中设置"
echo ""

# 使用 nohup 在后台运行，日志输出到 api_server.log
nohup python3 -m uvicorn api_server.main:app \
    --host "$HOST" \
    --port "$PORT" \
    --workers "$WORKERS" \
    --loop uvloop \
    --timeout-keep-alive 30 \
    --proxy-headers \
    --forwarded-allow-ips='*' \
    > api_server.log 2>&1 &

# 保存 PID
echo $! > api_server.pid

# 等待启动
sleep 3

# 检查是否成功
if kill -0 $(cat api_server.pid) 2>/dev/null; then
    echo "✓ 服务启动成功！PID: $(cat api_server.pid)"
    echo "  查看日志: tail -f api_server.log"
    echo "  停止服务: ./stop_api.sh"
else
    echo "✗ 服务启动失败，查看日志:"
    cat api_server.log
    exit 1
fi
