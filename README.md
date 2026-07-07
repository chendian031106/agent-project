# Douyin Crew — 抖音多智能体内容聚合系统

基于 **LangGraph + LangChain + FastAPI** 的多智能体研报生成系统。自动抓取抖音视频内容，经过语音转写、OCR 识别、智能分析，最终生成结构化 PDF 研报，并提供 RAG 知识库问答能力。

## 功能特性

- **智能爬取** — 自动抓取抖音视频元数据、下载音视频文件
- **语音转文字** — 基于 faster-whisper 的本地语音识别，保护隐私
- **OCR 文字识别** — 提取视频画面中的文字信息（EasyOCR）
- **多智能体分析** — 基于 LangGraph 编排的智能体工作流，每个环节独立可控
- **PDF 研报生成** — 自动生成结构化研究报告，支持分页、表格、列表
- **RAG 知识库** — 基于向量检索 + 关键词混合搜索的知识库，支持语义查询
  - **语义分块** — 按中文章节/段落/句子边界智能切分文档
  - **LLM 重排序** — 使用 qwen-turbo 对检索结果进行相关性重排，提升准确率
  - **LRU 缓存** — 常见查询结果自动缓存（TTL 5 分钟），加速响应
- **意图识别路由** — 基于 Few-Shot Prompt 的意图分类，自适应路由到对应业务流
- **降级策略** — 断路器、超时保护、降级兜底，确保系统不抛 500 错误
- **MCP 协议** — 兼容 JSON-RPC 2.0 协议，支持标准 MCP 客户端调用
- **流式响应** — 支持 SSE 流式推送研报生成进度
- **对话式 UI** — 基于 Streamlit 的智能助手界面

## 项目架构

```
┌─────────────────────────────────────────────────────────────┐
│                       Streamlit UI                           │
│                    会话式智能交互界面                          │
└────────────────────────┬────────────────────────────────────┘
                         │ HTTP / SSE
┌────────────────────────▼────────────────────────────────────┐
│                    FastAPI 服务层                              │
│   路由 /api/*  健康检查  MCP 端点  SSE 流式推送               │
└────────┬─────────┬──────────┬──────────┬─────────────────────┘
         │         │          │          │
         ▼         ▼          ▼          ▼
   ┌────────┐ ┌────────┐ ┌────────┐ ┌──────────────┐
   │爬虫智能体│ │分析智能体│ │RAG智能体│ │研报生成智能体   │
   │ Crawler│ │Analyzer│ │RAG     │ │ ReportAgent   │
   └───┬────┘ └───┬────┘ └───┬────┘ └───────┬───────┘
       │          │          │              │
       ▼          ▼          ▼              ▼
   ┌─────────────────────────────────────────────────────────┐
   │                    工具层 Tools                            │
   │  爬虫 │ 语音转写 │ OCR │ 向量检索 │ 重排序 │ 缓存 │ PDF  │
   └─────────────────────────────────────────────────────────┘
       │          │          │
       ▼          ▼          ▼
   ┌─────────────────────────────────────────────────────────┐
   │                    基础设施 Infrastructure                │
   │   PostgreSQL(pgvector) │ Redis │ LLM(DashScope) │ yt-dlp │
   └─────────────────────────────────────────────────────────┘
```

## 技术栈

| 类别 | 技术 |
|------|------|
| 后端框架 | FastAPI + Uvicorn |
| 前端界面 | Streamlit |
| 智能体框架 | LangChain + LangGraph + CrewAI |
| 大模型 | 阿里云百炼 Qwen-Plus / Qwen-Turbo / Qwen-Long |
| 语音识别 | faster-whisper（本地） |
| OCR | EasyOCR |
| 向量检索 | PostgreSQL + Python numpy 余弦相似度 |
| 嵌入模型 | text-embedding-v4 (DashScope) |
| 数据库 | PostgreSQL + pgvector |
| 缓存 | Redis / 内存 LRU 缓存 |
| 视频下载 | yt-dlp |
| PDF 生成 | ReportLab |
| 协议 | JSON-RPC 2.0 (MCP) |

## 快速开始

### 环境要求

- Python 3.10+
- PostgreSQL 15+（含 pgvector 扩展）
- Redis（可选，用于分布式缓存）

### 1. 克隆项目

```bash
git clone <repo-url>
cd douyin-crew
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置环境变量

复制 `.env` 文件并填入配置：

```bash
# 数据库
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_USER=postgres
POSTGRES_PASSWORD=your_password
POSTGRES_DB=douyin_crew

# 阿里云百炼 API（用于 LLM 和向量嵌入）
QWEN_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
QWEN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1

# Redis（可选）
REDIS_HOST=localhost
REDIS_PORT=6379

# LangSmith 监控（可选）
LANGCHAIN_API_KEY=lsv2_xxxxxxxxxxxxxxxxxxxx
```

### 4. 启动数据库

使用 Docker Compose 一键启动 PostgreSQL 和 Redis：

```bash
docker compose up -d
```

### 5. 初始化数据库

```bash
python -c "from database.session import init_db; init_db()"
```

### 6. 启动服务

**启动 API 服务：**

```bash
python run_api.py
# 服务运行在 http://localhost:8000
```

**启动 Web UI：**

```bash
python run_ui.py
# 界面访问 http://localhost:8501
```

## API 文档

启动后访问 http://localhost:8000/docs 查看 Swagger 文档。

### 主要接口

| 路由 | 方法 | 说明 |
|------|------|------|
| `/api/v1/chat/` | POST | 对话入口（含意图识别路由） |
| `/api/v1/chat/stream` | GET | SSE 流式对话 |
| `/api/v1/report/run` | POST | 触发研报生成工作流 |
| `/api/v1/report/stream` | GET | SSE 流式研报生成 |
| `/api/crawler/` | POST | 手动触发爬取 |
| `/api/knowledge/search` | POST | RAG 知识库搜索 |
| `/api/knowledge/add` | POST | 向知识库添加文档 |
| `/api/knowledge/stats` | GET | 知识库统计 |
| `/api/pdf/` | POST | 上传并处理 PDF 文档 |
| `/health` | GET | 健康检查 |
| `/mcp` | POST | MCP 协议端点（JSON-RPC 2.0） |

## 项目结构

```
douyin-crew/
├── agents/                    # 智能体定义
│   ├── base.py               # 基础智能体类
│   ├── crawler_agent.py      # 爬虫智能体
│   ├── analyzer_agent.py     # 分析智能体
│   ├── extractor_agent.py    # 信息提取智能体
│   ├── generator_agent.py    # 报告生成智能体
│   └── rag_agent.py          # RAG 问答智能体
├── api/                       # FastAPI 服务层
│   ├── main.py               # 应用入口、路由挂载、中间件
│   ├── dependencies.py       # 依赖注入
│   ├── routers/              # 路由模块
│   │   ├── chat.py           # 对话路由（含 SSE 流式）
│   │   ├── crawler.py        # 爬虫路由
│   │   ├── analysis.py       # 分析路由
│   │   ├── knowledge.py      # 知识库路由
│   │   ├── pdf.py            # PDF 处理路由
│   │   ├── report.py         # 研报生成路由
│   │   └── videos.py         # 视频管理路由
│   └── schemas/              # 请求/响应模型
│       ├── request.py
│       └── response.py
├── database/                  # 数据库层
│   ├── models.py             # SQLAlchemy 模型
│   ├── session.py            # 会话管理、初始化
│   └── vector_store.py       # 向量存储
├── infrastructure/            # 基础设施
│   ├── llm.py                # LLM 实例工厂
│   └── __init__.py
├── mcp/                       # MCP 协议实现
│   ├── server.py             # MCP 服务器
│   └── tools.py              # 工具注册表
├── tools/                     # 业务工具（核心逻辑）
│   ├── analyzer.py           # 内容分析
│   ├── degradation.py        # 降级策略（断路器、超时保护）
│   ├── douyin_crawler.py     # 抖音爬虫
│   ├── intent_classifier.py  # 意图分类（Few-Shot Prompt）
│   ├── llm_service.py        # LLM 调用服务
│   ├── ocr_service.py        # OCR 文字识别
│   ├── pdf_generator.py      # PDF 报告生成
│   ├── pdf_processor.py      # PDF 语义分块处理
│   ├── query_cache.py        # 查询缓存（LRU + TTL）
│   ├── rag_engine.py         # RAG 检索增强生成引擎
│   ├── reranker.py           # LLM 重排序器
│   └── speech_to_text.py     # 语音转文字
├── ui/                        # Streamlit 前端
│   └── main.py               # 对话式 UI
├── utils/                     # 工具模块
│   ├── config.py             # 配置管理（Pydantic Settings）
│   ├── logger.py             # 日志配置
│   └── redis_client.py       # Redis 客户端
├── workflow/                  # LangGraph 工作流
│   ├── content_analysis.py   # 内容分析工作流
│   ├── intent_router.py      # 意图路由工作流
│   ├── report_agent.py       # 研报生成智能体
│   └── video_processing.py   # 视频处理工作流
├── .env                       # 环境变量配置（不提交）
├── .gitignore
├── docker-compose.yml         # PostgreSQL + Redis
├── requirements.txt
├── run_api.py                 # 启动 API 服务
└── run_ui.py                  # 启动 Web UI
```

## 核心工作流

### 研报生成流程

```
用户输入 → 意图分类 → 路由决策
                        ├── >0.85 → 执行业务流程
                        │   爬取视频 → 语音转写 → OCR → 分析 → 生成研报
                        ├── 0.5~0.85 → 追问澄清
                        └── <0.5 → 降级兜底
```

### RAG 检索流程

```
用户查询 → 缓存检查(命中直接返回)
          └── 未命中 → 向量嵌入 → 余弦相似度搜索
                      → 关键词匹配 → 混合打分
                      → LLM 重排序 → 缓存结果 → 返回
```

## 降级策略

系统实现了完善的降级策略，确保在服务异常时不会返回 500 错误：

- **断路器** — 连续失败 3 次自动断开，30 秒后试探恢复
- **超时保护** — 支持同步/异步超时包装
- **降级兜底** — 爬虫、RAG、意图分类、LLM 调用均有降级方案
- **统一响应** — 所有降级响应遵循 `{success, degraded, message}` 格式

## 配置说明

主要配置项定义在 `utils/config.py` 中，通过 `.env` 文件加载。关键配置：

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `QWEN_API_KEY` | 阿里云百炼 API Key | - |
| `QWEN_BASE_URL` | 阿里云百炼 API 地址 | dashscope API |
| `POSTGRES_*` | PostgreSQL 连接配置 | localhost:5432 |
| `REDIS_*` | Redis 连接配置 | localhost:6379 |
| `LANGCHAIN_API_KEY` | LangSmith 监控 Key | - |
| `DOUYIN_COOKIE` | 抖音 Cookie（用于爬虫） | - |

## 许可证

MIT