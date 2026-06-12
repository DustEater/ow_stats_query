# OW API Server —— 生产部署指南

> 目标：把这个项目部署到公网服务器，给多人并发使用。
> 架构：**Nginx（反向代理 + HTTPS + 限流 + 安全头）→ uvicorn（FastAPI 应用层）→ 大神开放平台 API**

---

## 0. 前置要求

| 项目 | 建议规格 |
| --- | --- |
| CPU | 2 核（压力大可以 4 核） |
| 内存 | 2 GB（Python 应用 ~ 500 MB + 缓存 ~ 50 MB，其他给 Nginx/系统） |
| 磁盘 | 10 GB（日志占大头） |
| 操作系统 | Ubuntu 22.04 / Debian 12（本文档以此为例） |
| 域名 | 必须有一个解析到服务器 IP 的域名（如 `owapi.example.com`），用于申请 HTTPS 证书 |
| 防火墙 | 开放 `80`、`443`；Python 应用只监听 `127.0.0.1:8080`，**对外永远不直接暴露** |

> **最重要的安全原则**：Python 应用永远只监听 `127.0.0.1`，外网请求必须经过 Nginx。

---

## 1. 拉项目、建虚拟环境、安装依赖

```bash
# 建议把项目放在 /opt/ow-api
sudo mkdir -p /opt/ow-api
sudo chown -R $USER:$USER /opt/ow-api
cd /opt/ow-api

git clone https://github.com/YOUR-USER/astrbot_plugin_ow_dashen.git .

# 创建虚拟环境
python3 -m venv .venv
source .venv/bin/activate

# 安装核心依赖（uvloop 能显著提升高并发下的吞吐）
pip install --upgrade pip
pip install fastapi uvicorn[standard] pyyaml httpx uvloop pillow httpx-socks

# 可选：性能分析
pip install prometheus-client
```

---

## 2. 准备配置文件

所有敏感字段（API Key、TOKEN）**不要提交到 git**，推荐通过环境变量注入。

```bash
cd /opt/ow-api/api_server
cp config.yaml.example config.yaml    # 如果有的话
```

重点修改 `api_server/config.yaml`：

```yaml
# a) 大神账号（至少 1 个；建议 3 个互相轮询，抗风控）
dashen_accounts:
  - name: "primary"
    role_id: 525811241
    token: "c8bd6e5bc19d5ceaa94daef015eee977"
    enabled: true

# b) 服务器鉴权（务必换成随机长字符串）
server:
  api_key: "用 `openssl rand -hex 32` 生成的随机字符串"
  cors_origins:
    - "https://your-frontend.example.com"   # 你的前端页面域名
  enable_docs: false

# c) 速率限制（应用层兜底，Nginx 层是第一道）
rate_limit:
  requests_per_ip_per_minute: 60
  requests_per_api_key_per_minute: 300
  requests_per_user_token_per_minute: 30

# d) AI 锐评（若使用）
analysis:
  api_key: "sk-your-siliconflow-key"
  model: "deepseek-ai/DeepSeek-V4-Flash"
```

如果你想完全不把密钥放进 yaml，可以用环境变量覆盖：

```bash
export OW_SERVER_API_KEY=$(openssl rand -hex 32)
export OW_DASHEN_TOKEN=你的大神token
export OW_LLM_API_KEY=sk-xxx
```

---

## 3. 本地冒烟测试

先本机跑一下，确保能起来：

```bash
cd /opt/ow-api/api_server
source /opt/ow-api/.venv/bin/activate

# 单进程测试启动
uvicorn main:app --host 127.0.0.1 --port 8080 --reload

# 另开一个终端测试
curl -s http://127.0.0.1:8080/health | python3 -m json.tool
# 应该返回 {"status":"ok", ...}

# 测试受保护接口（需要带上 API Key）
API_KEY=$(grep '^  api_key:' config.yaml | awk '{print $2}' | tr -d '"')
curl -s -H "X-API-Key: $API_KEY" \
    "http://127.0.1:8080/api/profile?user_token=玩家token" | python3 -m json.tool
```

---

## 4. 配置 Nginx + HTTPS

### 4.1 安装 Nginx + Certbot

```bash
sudo apt update
sudo apt install -y nginx certbot python3-certbot-nginx

# 启用 gzip（可选，配置文件里已经包含）
sudo systemctl enable --now nginx
```

### 4.2 部署站点配置

```bash
cd /opt/ow-api
sudo cp deploy/nginx.conf.example /etc/nginx/sites-available/ow-api.conf

# 把里面的 owapi.example.com 替换为你的真实域名
sudo sed -i 's/owapi.example.com/你的真实域名/g' /etc/nginx/sites-available/ow-api.conf

# 软链到 sites-enabled
sudo ln -s /etc/nginx/sites-available/ow-api.conf /etc/nginx/sites-enabled/

# 删掉默认站点（如果存在）
sudo rm -f /etc/nginx/sites-enabled/default

# 测试配置
sudo nginx -t
# 看到 syntax is OK + test is successful 才能下一步

sudo systemctl reload nginx
```

### 4.3 申请 Let's Encrypt 证书

```bash
# 确保 80/443 端口开放，域名解析到服务器
sudo certbot --nginx -d 你的真实域名 --email 你的邮箱 --agree-tos -n

# 测试自动续期
sudo certbot renew --dry-run
```

完成后，Nginx 配置文件里的 443 server 块会被 Certbot 自动加上：

```
ssl_certificate     /etc/letsencrypt/live/你的域名/fullchain.pem;
ssl_certificate_key /etc/letsencrypt/live/你的域名/privkey.pem;
```

### 4.4 验证 HTTPS

```bash
curl -I https://你的域名/health
# 应看到 HTTP/2 200
```

---

## 5. 用 systemd 管理应用进程

### 5.1 创建专用用户（不建议用 root）

```bash
sudo useradd -r -s /bin/bash -d /opt/ow-api owapi
sudo chown -R owapi:owapi /opt/ow-api
sudo mkdir -p /var/log/ow-api
sudo chown owapi:owapi /var/log/ow-api
```

### 5.2 部署 unit 文件

```bash
cd /opt/ow-api
sudo cp deploy/ow-api.service.example /etc/systemd/system/ow-api.service

# 修改里面的 Environment 字段（特别是 OW_SERVER_API_KEY）
sudo nano /etc/systemd/system/ow-api.service

# 加载 + 启动
sudo systemctl daemon-reload
sudo systemctl enable --now ow-api

# 查看状态
sudo systemctl status ow-api
journalctl -u ow-api -f --since today   # 实时看日志
```

---

## 6. 压力测试与容量规划

安装 wrk（比 ab 更贴近真实高并发场景）：

```bash
sudo apt install -y wrk
```

### 6.1 健康检查接口（反映基础吞吐）

```bash
# 10 线程，200 并发，跑 30 秒
wrk -t10 -c200 -d30s http://127.0.0.1:8080/health
```

### 6.2 业务接口（带 API Key，验证缓存命中率）

```bash
# 对玩家 profile 做 60 秒压测（第 1 次冷启动后所有请求应走缓存）
API_KEY="你的API_KEY"
wrk -t10 -c100 -d60s -H "X-API-Key: $API_KEY" \
    "http://127.0.0.1:8080/api/profile?user_token=玩家token"

# 期间另开终端观察：
curl -s http://127.0.0.1:8080/health | python3 -m json.tool
# 看 cache.stats.hits_ratio 接近 1.0（> 0.9 为正常）
```

### 6.3 预期指标（经验值）

- `cache.stats.hits_ratio` > **0.9**（90%+ 的请求直接返回缓存）
- `http_request_duration_seconds` 平均 < **100 ms**（缓存命中时应 < 20 ms）
- 每秒 200~500 QPS 时，2 核服务器 CPU 应在 30%~60%
- **如果 hits_ratio 太低**：检查是否带了不同参数（比如随机 user_token），说明你的用户确实在查不同的人，此时应考虑**加更多大神账号 / 代理**而不是调大缓存

---

## 7. 监控 & 告警

### 7.1 用系统自带工具

```bash
# 应用层日志
journalctl -u ow-api -f

# Nginx 访问日志（已经是 JSON 格式，便于 grep / 送 Loki）
tail -f /var/log/nginx/ow-api.access.json | jq .

# 看 Python 进程
htop -p $(pgrep -f 'uvicorn api_server.main:app')

# 看 OpenMetrics
curl -s http://127.0.0.1:8080/metrics | head -40
```

### 7.2 接入 Prometheus / Grafana（推荐）

Prometheus 拉取配置（`prometheus.yml`）：

```yaml
scrape_configs:
  - job_name: "ow-api"
    static_configs:
      - targets: ["服务器内网IP:8080"]
    metrics_path: /metrics
    scrape_interval: 15s
```

Grafana 里可以做的面板：
- QPS（`http_requests_total` 求 rate）
- P50 / P95 响应延迟（`http_request_duration_seconds` histogram）
- 缓存命中率（`cache_hits_total / (cache_hits_total + cache_misses_total)`）
- 活跃并发请求数（`http_requests_in_flight`）

### 7.3 告警阈值建议

| 指标 | 严重级别 | 阈值 |
| --- | --- | --- |
| 5xx rate | 高 | 5 分钟内 > 1% |
| 缓存命中率 | 中 | 10 分钟内 < 0.7 |
| 活跃请求数 | 高 | 持续 > 100 |
| 429 rate | 中 | 5 分钟内 > 5%（可能限流太紧，或者有人在刷） |

---

## 8. 常见问题 & 排查清单

### 8.1 `401 无效的 X-API-Key`

说明请求没有带正确的 `X-API-Key` 头。前端调用示例：

```javascript
const resp = await fetch("https://你的域名/api/profile?user_token=xxx", {
    headers: { "X-API-Key": "你在 config.yaml 里配的长字符串" },
});
```

### 8.2 `429 请求过于频繁`

- **客户端视角**：你在短时间内发了太多请求；等几秒再试。
- **运维视角**：查看 `journalctl -u ow-api | grep -i rate`，如果大量日志：
  - 正常业务需要 → 调大 `rate_limit.requests_per_api_key_per_minute`
  - 恶意刷接口 → 在 Nginx 层把这个 IP 加到 `deny` 列表：
    ```
    location / { deny 恶意IP; allow all; ... }
    ```

### 8.3 缓存命中率极低

- 检查是否每个请求的 `user_token` 都不一样（真实的高并发不同用户查询会这样）→ 这是**正常**。此时应把 TTL 视为“同一个人 10 分钟内只查一次上游”，而不是全局限流。
- 真正的瓶颈在上游大神 API 的 QPS，而非服务器 CPU。此时解决方案是：**加账号 + 加代理**（见下一节）。

### 8.4 静态资源（如有前端页面）404

在 Nginx 配置的 443 server 块里，取消对 `/static/` 的注释，并把 `alias` 指向前端 `dist` 目录。

### 8.5 Nginx 报 Permission denied 读取静态文件

不要 `chown -R www-data` 整个目录。正确做法：
- 前端构建产物放在 `/opt/ow-api/api_server/static/`，权限保持部署用户
- 给 `www-data` 至少加**目录的 x 权限**和**文件的 r 权限**：
  ```bash
  chmod -R a+rX /opt/ow-api/api_server/static/
  ```

---

## 9. 多账号 + 多代理扩展（抗风控核心）

当单账号频繁遇到 `429 / 风控失败` 时，按以下步骤扩展：

### 9.1 在 `config.yaml` 里多加几个账号

```yaml
dashen_accounts:
  - name: "primary"
    role_id: 11111
    token: "token1"
    enabled: true
  - name: "secondary"
    role_id: 22222
    token: "token2"
    enabled: true
  - name: "tertiary"
    role_id: 33333
    token: "token3"
    enabled: true

network:
  upstream_proxies:
    - "http://user:pass@proxy1.example.com:8080"
    - "http://user:pass@proxy2.example.com:8080"
    - "socks5://user:pass@proxy3.example.com:1080"
```

应用层会：
- 按账号轮询
- 单账号请求失败后自动冷却 `dashen_global.account_failure_cooldown_seconds`
- 多代理随机挑选，进一步分散出口 IP

### 9.2 经验配比

- **3 个账号 + 3 个代理** → 理论上支撑约 5 ~ 10 倍于单账号单 IP 的并发
- 真实业务里，如果 hits_ratio 在 0.7 以上，大部分请求根本不会触发上游调用

---

## 10. 运维手册（SOP）

| 场景 | 命令 |
| --- | --- |
| 更新代码后重启应用 | `sudo systemctl restart ow-api` |
| 修改 Nginx 配置 | `sudo nginx -t && sudo systemctl reload nginx` |
| 查看最近 100 行错误 | `journalctl -u ow-api -n 100 -p err` |
| 手动续期证书 | `sudo certbot renew --force-renewal && sudo systemctl reload nginx` |
| 临时封禁 IP | 在 Nginx `location / { ... }` 顶部加 `deny IP;`，然后 `nginx -t && reload` |
| 清缓存（强制刷新） | `curl -X POST -H "X-API-Key: $API_KEY" http://127.0.0.1:8080/admin/cache/clear`（若已实现该接口；否则直接 `sudo systemctl restart ow-api`） |

---

## 11. 架构回顾

```
                    ┌─────────────────────────────────────┐
   浏览器 / 客户端  │  HTTPS（TLS 1.2+，HTTP/2，Gzip）     │
                    │  安全响应头（HSTS / CSP / X-Frame）  │
                    │  限流（120 req/IP/min + 600/key/min）│
                    └──────────────┬──────────────────────┘
                                   │ HTTPS
                                   ▼
                        ┌──────────────────────┐
                        │   Nginx (反代层)      │
                        │   - keepalive 64      │
                        │   - proxy_pass → 8080 │
                        │   - 日志 JSON         │
                        └──────────────┬────────┘
                                   │ HTTP 长连接
                                   ▼
                        ┌──────────────────────┐
                        │ uvicorn workers (×2) │
                        │ FastAPI + cache.py   │
                        │ ratelimit.py（兜底）  │
                        │ metrics.py           │
                        └──────────────┬────────┘
                                   │ HTTPS（多账号 + 多代理）
                                   ▼
                        ┌──────────────────────┐
                        │  大神开放平台 API     │
                        └──────────────────────┘
```

**关键保障汇总**：
- ✅ 全链路 HTTPS + HTTP/2
- ✅ Nginx 级限流（IP / API Key） + 应用级限流双保险
- ✅ 响应缓存（TTL 从 5 分钟到 1 天不等，按接口设计）
- ✅ 严格 CORS（只允许你自己的前端域名）
- ✅ X-API-Key 鉴权（调用方必须带正确 key）
- ✅ Prometheus 指标 → Grafana 面板 + 告警
- ✅ 多账号 + 多代理 → 抗上游风控和限流
- ✅ JSON 日志 → 可送 Loki / ELK 做审计
