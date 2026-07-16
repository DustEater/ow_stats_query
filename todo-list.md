# 微信小程序开发 TODO List

> 路线：**用现有 API 服务 + 开发微信小程序前端**

---

## 阶段一：基础设施准备（服务器 + 域名 + HTTPS）

- [ ] **1.1 购买云服务器**
  - 建议：2 核 2G ~ 2 核 4G，Ubuntu 22.04
  - 厂商：阿里云 / 腾讯云 / 华为云（¥50-100/月）

- [ ] **1.2 购买并备案域名**
  - 如 `ow-api.example.com`（¥30-80/年）
  - ICP 备案：10-20 个工作日
  - 域名 DNS 解析 A 记录指向服务器公网 IP

- [ ] **1.3 服务器部署 API 服务**
  - 安装 Python 虚拟环境，安装依赖
  - 配置 `config.yaml`（大神账号、API Key、LLM 等）
  - 用 systemd 管理 uvicorn 进程（参考 `deploy/ow-api.service.example`）

- [ ] **1.4 配置 Nginx 反向代理 + HTTPS**
  - 安装 Nginx，部署站点配置（参考 `deploy/nginx.conf.example`）
  - 用 certbot 申请 Let's Encrypt SSL 证书
  - 验证 `https://你的域名/health` 返回正常

- [ ] **1.5 小程序后台配置**
  - 在微信公众平台注册小程序账号
  - 小程序管理后台 → 开发设置 → 配置 `request 合法域名`：`https://你的域名`
  - 配置不校验合法域名（调试期可临时开启，上线前必须配好）

---

## 阶段二：微信小程序前端开发

### 2.1 项目初始化

- [ ] **2.1.1 安装微信开发者工具**
  - 下载并安装微信开发者工具（稳定版）
  - 创建小程序项目（选择 JavaScript 基础模板）

- [ ] **2.1.2 设计小程序目录结构**

```
miniprogram/
├── app.js                 # 全局逻辑
├── app.json               # 全局配置
├── app.wxss               # 全局样式
├── sitemap.json
├── project.config.json
├── utils/
│   ├── api.js             # API 请求封装（wx.request）
│   ├── constants.js       # 常量、配置
│   └── util.js            # 工具函数
├── pages/
│   ├── index/             # 首页（功能导航 + BattleTag 绑定）
│   ├── profile/           # 玩家资料
│   ├── matches/           # 最近战绩
│   ├── match-detail/      # 对局详情
│   ├── analyze/           # 对局锐评（AI）
│   ├── rank-history/      # 段位历史
│   ├── strength/          # 强度分析（快速/竞技）
│   ├── sameplay/          # 同玩查询
│   ├── summary/           # 对局总结
│   ├── hero-pick-rate/    # 英雄热度
│   ├── hero-perk/         # 英雄威能
│   ├── hero-wiki/         # 英雄维基
│   ├── shop/              # 守望商店
│   ├── patch-notes/       # 补丁说明
│   └── search/            # 玩家搜索
└── components/
    ├── image-viewer/      # 图片展示组件（base64）
    └── progress-bar/      # 进度条组件（SSE）
```

### 2.2 通用层开发

- [ ] **2.2.1 封装 API 请求模块**（`utils/api.js`）
  - 封装 `wx.request`，统一加 `X-API-Key` header
  - 封装错误处理、超时、loading 状态
  - 封装 token 自动管理（获取、存储、携带）

- [ ] **2.2.2 实现用户系统**
  - 小程序 `wx.login()` 获取 code
  - 对接现有 `/api/token/new` 接口生成 user_token
  - 用 `wx.setStorageSync` 持久化 token
  - BattleTag 绑定/解绑功能（调用 `/api/bind`、`/api/unbind`）

- [ ] **2.2.3 图片展示组件**
  - 处理后端返回的 base64 图片数据
  - 用 `<image>` 标签展示 `data:image/png;base64,...`
  - 支持图片预览（点击放大）

- [ ] **2.2.4 进度条组件（SSE）**
  - 对于流式查询接口，用 `wx.request` 长连接模拟 SSE
  - 解析 `data:` 行，更新进度条

### 2.3 各功能页面开发（共 14 个页面）

> 每个页面的工作模式基本相同：拼参数 → 调 API → 展示返回的图片或文本。

- [ ] **2.3.1 首页**（`pages/index/`）
  - 功能导航网格（参考现有 `index.html` 的布局和功能列表）
  - BattleTag 绑定输入框
  - 展示绑定额外信息

- [ ] **2.3.2 玩家资料**（`pages/profile/`）
  - 输入：BattleTag（可选，默认用绑定账号）
  - 输出：展示 base64 图片

- [ ] **2.3.3 最近战绩**（`pages/matches/`）
  - 输入：BattleTag + 场数
  - 输出：展示图片

- [ ] **2.3.4 对局详情**（`pages/match-detail/`）
  - 输入：BattleTag + 序号
  - 输出：展示图片

- [ ] **2.3.5 对局锐评**（`pages/analyze/`）
  - 输入：BattleTag + 序号
  - 输出：展示 AI 分析文本或图片

- [ ] **2.3.6 段位历史**（`pages/rank-history/`）
  - 输入：BattleTag
  - 输出：展示图片

- [ ] **2.3.7 强度分析**（`pages/strength/`）
  - 输入：BattleTag + 场数 + 模式（快速/竞技）
  - 输出：展示图片

- [ ] **2.3.8 同玩查询**（`pages/sameplay/`）
  - 输入：玩家1 + 玩家2 + 场数
  - 输出：展示文本

- [ ] **2.3.9 对局总结**（`pages/summary/`）
  - 输入：BattleTag + 范围（今日/昨日/7天）
  - 输出：展示图片

- [ ] **2.3.10 英雄热度**（`pages/hero-pick-rate/`）
  - 输入：模式 + 段位
  - 输出：展示图片（无需登录）

- [ ] **2.3.11 英雄威能**（`pages/hero-perk/`）
  - 输入：英雄名
  - 输出：展示图片（无需登录）

- [ ] **2.3.12 英雄维基**（`pages/hero-wiki/`）
  - 输入：英雄名 + 问题（可选）
  - 输出：展示图片（无需登录）

- [ ] **2.3.13 守望商店**（`pages/shop/`）
  - 无输入参数
  - 输出：展示图片（无需登录）

- [ ] **2.3.14 补丁说明**（`pages/patch-notes/`）
  - 输入：类型（最新/小更新/大更新）
  - 输出：展示图片（无需登录）

- [ ] **2.3.15 玩家搜索**（`pages/search/`）
  - 输入：关键字（BattleTag）
  - 输出：展示文本（无需登录）

---

## 阶段三：联调测试与发布

- [ ] **3.1 真机调试**
  - 用微信开发者工具的手机预览功能
  - 测试所有 14 个功能页面的 API 调用
  - 测试 BattleTag 绑定和解绑流程
  - 测试图片 base64 在小程序中的渲染

- [ ] **3.2 兼容性测试**
  - Android 和 iOS 真机测试
  - 网络切换测试（WiFi / 4G / 5G）
  - 弱网环境测试（请求超时、重试）

- [ ] **3.3 体验优化**
  - 页面加载 loading 状态
  - 请求失败重试/提示
  - 缓存已查询的数据（减少重复请求）
  - 下拉刷新功能

- [ ] **3.4 小程序审核发布**
  - 提交微信小程序审核
  - 准备小程序图标、描述、截图
  - 确保所有功能符合微信小程序规范
  - 审核通过后发布上线

---

## 附录：API 端点速查表

| 功能 | API 端点 | 鉴权 | 返回类型 |
|------|---------|------|---------|
| 玩家资料 | `GET /api/profile` | 需 X-API-Key | 图片(base64) |
| 最近战绩 | `GET /api/matches` | 需 X-API-Key | 图片(base64) |
| 对局详情 | `GET /api/match-detail` | 需 X-API-Key | 图片(base64) |
| 对局锐评 | `GET /api/analyze` | 需 X-API-Key | 文本/图片 |
| 段位历史 | `GET /api/rank-history` | 需 X-API-Key | 图片(base64) |
| 快速强度 | `GET /api/quick-strength` | 需 X-API-Key | 图片(base64) |
| 竞技强度 | `GET /api/competitive-strength` | 需 X-API-Key | 图片(base64) |
| 同玩查询 | `GET /api/sameplay` | 需 X-API-Key | 文本 |
| 同玩详情 | `GET /api/sameplay-detail` | 需 X-API-Key | 文本 |
| 同玩锐评 | `GET /api/sameplay-analyze` | 需 X-API-Key | 文本 |
| 对局总结 | `GET /api/summary` | 需 X-API-Key | 图片(base64) |
| 英雄热度 | `GET /api/hero-pick-rate` | 需 X-API-Key | 图片(base64) |
| 英雄威能 | `GET /api/hero-perk` | 需 X-API-Key | 图片(base64) |
| 英雄维基 | `GET /api/hero-wiki` | 需 X-API-Key | 图片(base64) |
| 守望商店 | `GET /api/shop` | 需 X-API-Key | 图片(base64) |
| 补丁说明 | `GET /api/patch-notes` | 需 X-API-Key | 图片(base64) |
| 玩家搜索 | `GET /api/search-player` | 需 X-API-Key | 文本 |
| 生成 token | `GET /api/token/new` | 无 | JSON |
| 绑定账号 | `POST /api/bind` | 无 | JSON |
| 解绑账号 | `POST /api/unbind` | 无 | JSON |
| 查询绑定 | `GET /api/my-bind` | 无 | JSON |