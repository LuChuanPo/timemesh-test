# ADR 001: TimeMesh 后端技术栈选型

**Status:** Accepted  
**Date:** 2026-05-02  
**Authors:** AI CTO  

---

## Context

TimeMesh 是一个跨时区会议调度工具。核心需求：
- 识别用户所在时区（IP 推断 + 手动输入）
- 在多个不同时区参与者之间推荐最优会议时间
- 支持未来扩展：实时状态同步、日历集成

系统需要：低延迟 API 响应、准确的时区计算、可维护的代码库、合理的部署成本。

---

## 决策点 1：后端框架

### 选项对比

| 维度 | Node.js Express | FastAPI (Python) | Go (net/http / Gin) |
|------|----------------|-----------------|---------------------|
| 时区库生态 | 较弱（moment-timezone 停维护） | 优秀（zoneinfo 内置标准库） | 一般（需第三方库） |
| 性能 | 中（事件循环，I/O 密集型佳） | 高（async + uvicorn，接近 Go） | 极高（编译型） |
| 开发速度 | 中 | 快（类型提示 + 自动文档） | 慢（冗长模板代码） |
| 自动 API 文档 | 需额外配置（swagger-jsdoc） | 内置（/docs Swagger UI） | 需额外配置 |
| 团队可维护性 | 高（JS 通用） | 高（Python 数据科学友好） | 中（Go 专属人才） |
| 时区算法适配 | 需 date-fns-tz / Luxon | Python zoneinfo（PEP 615，3.9+） | time.LoadLocation |

### 推荐：**FastAPI (Python)**

### 推荐理由
Python `zoneinfo` 模块（标准库，PEP 615）对 IANA 时区数据库有原生支持，夏令时（DST）转换语义正确，无需第三方依赖。FastAPI 的异步支持满足 I/O 密集型调用（ip-api.com 查询），自动生成 OpenAPI 文档降低集成成本。

### 取舍说明
Go 性能更高，但时区计算需要引入 `github.com/evanoberholster/timezoneLookup` 等第三方库，且开发速度慢。Express 放弃原因：moment-timezone 已停止维护，date-fns-tz 社区分裂，维护风险高。

---

## 决策点 2：数据库

### 选项对比

| 维度 | PostgreSQL | MongoDB |
|------|-----------|---------|
| 时区数据存储 | TIMESTAMPTZ 原生支持 UTC + 时区 | ISODate 仅存 UTC，时区语义需应用层处理 |
| 事务支持 | 完整 ACID | 有限（单文档原子性） |
| 会议时间槽查询 | 强（范围查询 + 索引） | 一般（聚合管道复杂） |
| Schema 灵活性 | 需迁移（优点：约束强） | 无 Schema（优点：迭代快） |
| 云托管成本 | Railway / Supabase 免费层可用 | MongoDB Atlas 免费层 512MB |
| 运维复杂度 | 低 | 低 |

### 推荐：**PostgreSQL**

### 推荐理由
`TIMESTAMPTZ` 列类型在存储时自动转换为 UTC，读取时按会话时区还原，消除时区存储歧义。会议时间范围查询（`tstzrange`）和 GiST 索引天然契合调度场景。Railway 提供免费 PostgreSQL 实例，部署无额外成本。

### 取舍说明
MongoDB 文档模型对"参与者偏好"等半结构化数据更灵活，但时区语义完全依赖应用层，容易引入 off-by-one 错误。MVP 阶段 Schema 稳定，PostgreSQL 的强约束是优势而非负担。

---

## 决策点 3：实时通信

### 选项对比

| 维度 | WebSocket | SSE (Server-Sent Events) | Polling |
|------|----------|--------------------------|---------|
| 双向通信 | 是 | 否（单向，服务器→客户端） | 否 |
| 实现复杂度 | 中（需维护连接状态） | 低（HTTP 长连接） | 低 |
| 浏览器支持 | 全（IE10+） | 全（IE 需 polyfill） | 全 |
| 服务器资源 | 每连接常驻内存 | 每连接常驻内存 | 按需（无常驻） |
| 防火墙穿透 | 偶有问题（ws:// 端口） | 好（标准 HTTP 443） | 好 |
| FastAPI 支持 | 原生（`WebSocket` 路由） | 原生（`StreamingResponse`） | 原生（普通路由） |

### 推荐：**WebSocket**

### 推荐理由
会议调度场景需要服务端推送（参与者接受/拒绝通知）和客户端发送（实时编辑会议时间），SSE 只能单向，需要额外 HTTP 请求补充客户端→服务端通道。WebSocket 双向通信在一个连接内完成，减少连接开销。FastAPI 原生支持 `WebSocket` 路由，实现成本低。

### 取舍说明
MVP 阶段若仅需推送通知，SSE 复杂度更低。随产品迭代（协同编辑时间槽），WebSocket 是必然方向，早期选型避免后续重构。Polling 仅作兜底方案（弱网环境降级）。

---

## 决策点 4：部署方式

### 选项对比

| 维度 | Vercel | Railway | AWS (ECS/Lambda) |
|------|--------|---------|------------------|
| FastAPI 支持 | 有限（Serverless 函数，冷启动） | 原生容器，无冷启动 | 原生容器或 Lambda |
| WebSocket 支持 | 不支持（Serverless 无法维持连接） | 支持（持久进程） | 支持（ECS 持久） |
| PostgreSQL | 需外挂（PlanetScale/Supabase） | 内置（同平台托管） | RDS（额外费用） |
| 免费层 | 慷慨（静态站点优先） | 有（$5/月额度） | 无（仅 12 个月试用） |
| 运维复杂度 | 极低 | 低 | 高 |
| 生产就绪度 | 中（适合前端/JAMstack） | 高（全栈应用） | 极高（企业级） |

### 推荐：**Railway**

### 推荐理由
Railway 支持 FastAPI 容器部署（无冷启动）和 WebSocket 持久连接，内置 PostgreSQL 同平台托管，无需跨云服务配置。$5/月免费额度覆盖 MVP 阶段流量。一键从 GitHub 部署，CI/CD 零配置。

### 取舍说明
Vercel 因 Serverless 架构不支持 WebSocket 持久连接，直接排除。AWS 运维成本在 MVP 阶段不可接受（需 VPC、IAM、ELB 配置）。Railway 的局限：全球 CDN 节点少（主要 US/EU），若用户集中在亚洲需评估延迟。

---

## 决策点 5：时区处理库

### 选项对比

| 维度 | date-fns-tz (JS) | Luxon (JS) | Python zoneinfo (stdlib) | Python pytz (第三方) |
|------|-----------------|-----------|--------------------------|---------------------|
| 维护状态 | 活跃（但依赖 date-fns） | 活跃（Moment.js 继任） | 标准库（Python 3.9+，永久维护） | 活跃但设计有缺陷 |
| DST 处理正确性 | 中（fold 处理有 edge case） | 高 | 高（PEP 495 fold 支持） | 中（`localize()` API 不直观，易误用） |
| IANA 数据库 | 依赖 `@date-fns/tz` 打包 | 内置（随 Luxon 版本更新） | 系统 `tzdata` 或 `tzdata` PyPI 包 | 内嵌（需手动更新） |
| API 设计 | 函数式（与 date-fns 一致） | 不可变对象（DateTime） | 内置 `datetime` 集成 | 需显式 `localize()`，易产生 naive datetime |
| 二进制大小 | 小（按需 tree-shake） | 中（~67KB gzip） | 0（标准库） | 小 |
| 语言适配 | JS/TS 专用 | JS/TS 专用 | Python 专用 | Python 专用 |

### 推荐：**Python zoneinfo（标准库）**

### 推荐理由
`zoneinfo` 是 Python 3.9+ 标准库（PEP 615），无需安装第三方依赖，消除版本锁定风险。正确处理 DST 折叠（`fold` 属性），`datetime` 对象天然支持 `ZoneInfo` 作为 `tzinfo`。配合 `tzdata` PyPI 包可在无系统时区数据的容器中正常运行。

### 取舍说明
`pytz` 的 `localize()` / `normalize()` API 设计被 Python 核心开发者视为历史错误（见 PEP 615 动机章节），极易产生 naive datetime 陷阱。`date-fns-tz` 和 Luxon 是 JavaScript 生态，本项目后端选 Python，无需考虑。

---

## Consequences

- 所有时区计算使用 `zoneinfo.ZoneInfo`，不引入 `pytz`
- 部署目标：Railway（容器 + PostgreSQL 同平台）
- 实时推送：WebSocket（`/ws/meeting/{session_id}`）
- 数据库时间戳列统一使用 `TIMESTAMP WITH TIME ZONE`（存 UTC）
- 系统容器需安装 `tzdata`（`RUN pip install tzdata`）
