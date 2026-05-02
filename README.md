# TimeMesh

**跨时区会议调度工具** — 后端核心服务

---

## 项目简介

TimeMesh 帮助分布在不同时区的团队找到最优的会议时间。核心功能：

- **时区识别 API** — 通过 IP 或时区字符串解析 IANA 时区名、UTC 偏移及 DST 状态
- **会议时间推荐** — 在多时区参与者中，算法筛选出未来 7 天内评分最高的 5 个时间槽

**技术栈：** FastAPI · Python 3.11+ · zoneinfo（标准库）· pytest

---

## 目录结构

```
timemesh-test/
├── README.md
├── requirements.txt
├── docs/
│   └── adr/
│       └── 001-tech-stack.md   # 架构决策记录
├── src/
│   ├── main.py                 # FastAPI 应用入口
│   ├── timezone_api.py         # Module A：时区识别
│   └── meeting_scheduler.py    # Module B：会议推荐算法
└── tests/
    ├── test_timezone_api.py
    └── test_meeting_scheduler.py
```

---

## 快速启动

### 环境要求

- Python 3.11+
- pip

### 安装依赖

```bash
pip install -r requirements.txt
```

### 启动开发服务器

```bash
cd src
uvicorn main:app --reload --port 8000
```

访问 API 文档：[http://localhost:8000/docs](http://localhost:8000/docs)

---

## API 示例

### 健康检查

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

### Module A：时区识别

```bash
# 通过时区字符串
curl -X POST http://localhost:8000/api/timezone/identify \
  -H "Content-Type: application/json" \
  -d '{"timezone_str": "Asia/Shanghai"}'
# {"iana_name":"Asia/Shanghai","utc_offset":"+08:00","is_dst":false}

# 通过 IP 地址（使用 ip-api.com 免费接口）
curl -X POST http://localhost:8000/api/timezone/identify \
  -H "Content-Type: application/json" \
  -d '{"ip": "8.8.8.8"}'
# {"iana_name":"America/Chicago","utc_offset":"-05:00","is_dst":false}
```

**错误处理：**

```bash
# 无效时区字符串 → 422
curl -X POST http://localhost:8000/api/timezone/identify \
  -H "Content-Type: application/json" \
  -d '{"timezone_str": "Invalid/Zone"}'
# {"detail":"Unknown timezone: 'Invalid/Zone'"}

# 两个字段均为空 → 422
curl -X POST http://localhost:8000/api/timezone/identify \
  -H "Content-Type: application/json" \
  -d '{}'
# {"detail":[{"msg":"At least one of 'ip' or 'timezone_str' must be provided."}]}
```

### Module B：会议时间推荐

```bash
curl -X POST http://localhost:8000/api/meeting/suggest \
  -H "Content-Type: application/json" \
  -d '{
    "participants": [
      {"name": "Alice", "timezone": "Europe/London",      "work_start": "09:00", "work_end": "18:00"},
      {"name": "Bob",   "timezone": "Asia/Shanghai",      "work_start": "09:00", "work_end": "18:00"},
      {"name": "Carol", "timezone": "America/Los_Angeles","work_start": "09:00", "work_end": "18:00"}
    ]
  }'
```

响应示例（截断）：

```json
{
  "slots": [
    {
      "utc_start": "2026-01-16T09:00:00Z",
      "utc_end":   "2026-01-16T10:00:00Z",
      "comfort_score": 0.7,
      "participants_in_work": 2,
      "participants_not_sleeping": 3,
      "total_participants": 3,
      "local_times": [
        {"name": "Alice",  "timezone": "Europe/London",       "local_time": "2026-01-16T09:00:00+00:00", "in_work_hours": true,  "is_sleeping": false},
        {"name": "Bob",    "timezone": "Asia/Shanghai",       "local_time": "2026-01-16T17:00:00+08:00", "in_work_hours": true,  "is_sleeping": false},
        {"name": "Carol",  "timezone": "America/Los_Angeles", "local_time": "2026-01-16T01:00:00-08:00", "in_work_hours": false, "is_sleeping": true}
      ]
    }
  ]
}
```

**评分公式：**

```
comfort_score = (工作时间内人数 / 总人数) × 0.7
              + (非睡眠时间人数 / 总人数) × 0.3
```

睡眠窗口：本地时间 23:00–07:00

---

## 测试

### 运行全部测试

```bash
cd /path/to/timemesh-test
pytest tests/ -v
```

### 运行并生成覆盖率报告

```bash
pytest tests/ --cov=src --cov-report=term-missing
```

### 目标覆盖率

≥ 80%（由 pytest-cov 验证）

---

## 架构决策

详见 [docs/adr/001-tech-stack.md](docs/adr/001-tech-stack.md)

五个关键决策点：后端框架、数据库、实时通信、部署方式、时区处理库。

---

## License

MIT