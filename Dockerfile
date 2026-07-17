# ============================================================================
# OW Stats Query API - Dockerfile
# 用于微信云托管 或 任意 Docker 环境部署
# 构建镜像：docker build -t ow-api .
# 运行容器：docker run -d -p 8080:8080 --name ow-api ow-api
# ============================================================================

# ---- 构建阶段 ----
FROM python:3.11-slim AS builder

WORKDIR /app

# 只复制依赖文件，利用 Docker 缓存层
COPY requirements_for_api.txt .

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements_for_api.txt && \
    # 微信云托管健康检查需要 curl
    apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

# ---- 运行阶段 ----
FROM python:3.11-slim

WORKDIR /app

# 从 builder 阶段复制 Python 环境和 curl
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder /usr/bin/curl /usr/bin/curl

# 复制项目代码
COPY . .

# 创建必要的数据目录
RUN mkdir -p /app/data/ow_api/overstats/db \
    /app/data/ow_api/overstats/cache_img \
    /app/data/ow_api/overstats/query_tool_assets \
    /app/data/ow_api/overstats/dashen_summary_runtime_cache \
    /app/data/ow_api/overstats/ow_hero_wiki \
    /app/data/ow_api/overstats/ow_shop \
    /app/data/ow_api/overstats/patch_notes \
    /app/api_server/data

# Docker 环境默认的 bindings.json 路径
ENV OW_BINDINGS_FILE="/app/api_server/data/bindings.json"

# 微信云托管默认监听 8080
EXPOSE 8080

# 健康检查
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -sf http://localhost:8080/health || exit 1

# 启动命令
# 所有敏感配置通过环境变量传入（见下方说明）
CMD ["python3", "-m", "uvicorn", "api_server.main:app", \
    "--host", "0.0.0.0", \
    "--port", "8080", \
    "--workers", "1", \
    "--loop", "uvloop", \
    "--timeout-keep-alive", "30", \
    "--proxy-headers", \
    "--forwarded-allow-ips", "*"]