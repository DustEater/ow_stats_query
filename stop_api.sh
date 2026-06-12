#!/bin/bash
# ============================================================================
# OW API Server - 停止脚本
# ============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ -f "api_server.pid" ]; then
    PID=$(cat api_server.pid)
    if kill -0 "$PID" 2>/dev/null; then
        echo "正在停止 API 服务 (PID: $PID)..."
        kill "$PID"
        sleep 2
        if kill -0 "$PID" 2>/dev/null; then
            echo "强制停止..."
            kill -9 "$PID"
        fi
        echo "✓ 服务已停止"
        rm -f api_server.pid
    else
        echo "进程不存在 (PID: $PID)"
        rm -f api_server.pid
    fi
else
    echo "未找到运行中的服务"
fi

# 额外清理：可能还有残留的 uvicorn 进程
if pgrep -f "uvicorn api_server.main:app" > /dev/null 2>&1; then
    echo "发现残留进程，正在清理..."
    pkill -f "uvicorn api_server.main:app" 2>/dev/null || true
fi
