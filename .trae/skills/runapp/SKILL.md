---
name: "runapp"
description: "启动 FastAPI 后端服务和前端页面。Invoke when user wants to run/start/launch the app, or when user says /runapp."
---

# RunApp — 一键启动应用

用于启动项目的 **FastAPI 后端** 和 **前端页面**。

## 何时调用

- 用户说「启动应用」「运行项目」「/runapp」等
- 用户需要查看前端页面或调用后端接口前
- 需要验证项目是否能正常运行时

## 启动前检查

在启动前，按顺序执行以下检查：

### 1. 检查环境变量文件

确认项目根目录下存在 `.env` 文件，且包含必要的配置：

```
LLM_API_KEY=...
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_USER=postgres
POSTGRES_PASSWORD=...
POSTGRES_DB=...
```

如果 `.env` 不存在，从 `.env.example` 复制一份并提醒用户填写必要配置。

### 2. 检查 Python 依赖

确认已安装依赖：

```bash
pip install -r requirements.txt
```

### 3. 检查 PostgreSQL 服务

确保 PostgreSQL 服务已启动，且 `pgvector` 扩展可用。
如果使用 Docker，先运行 `docker-compose up -d postgres-db`。

## 启动方式

### 方式一：双终端本地启动（推荐开发用）

在项目根目录下，分别打开两个终端：

**终端 1 — 启动 FastAPI 后端：**

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

- 后端地址：http://localhost:8000
- API 文档：http://localhost:8000/docs

**终端 2 — 启动前端界面：**

```bash
# 根据项目实际前端框架调整命令
# 例如 Streamlit:
streamlit run app/streamlit/main.py --server.port 8501
# 或 Vue/React 前端:
# cd frontend && npm run dev
```

- 前端地址：http://localhost:8501（或实际端口）

> 注意：必须先启动后端，再启动前端。前端通过 HTTP 调用后端接口。

### 方式二：Docker Compose 一键启动（推荐演示用）

```bash
docker-compose up -d
```

启动后访问：
- 前端：http://localhost:8501
- 后端：http://localhost:8000
- API 文档：http://localhost:8000/docs

## Windows PowerShell 启动脚本

如果需要单命令启动（两个进程在后台运行），可以使用以下 PowerShell 命令：

```powershell
# 启动后端（后台运行）
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PWD'; uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"

# 等待后端启动
Start-Sleep -Seconds 3

# 启动前端（后台运行）
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PWD'; streamlit run app/streamlit/main.py --server.port 8501"
```

## 验证启动成功

启动后执行以下检查：

1. **后端健康检查**：访问 http://localhost:8000/health，应返回 `{"status":"ok"}`
2. **前端页面**：访问前端地址，应显示应用界面
3. **后端连接**：前端页面应显示后端连接状态

## 停止服务

- **本地启动**：在对应终端按 `Ctrl+C` 停止
- **Docker 启动**：执行 `docker-compose down`

## 常见问题

| 问题 | 解决方案 |
|------|---------|
| 端口 8000/8501 被占用 | 修改启动命令中的端口号，或结束占用进程 |
| 后端连接失败 | 检查后端是否正常启动，确认 `.env` 配置正确 |
| 依赖缺失 | 重新执行 `pip install -r requirements.txt` |
| PostgreSQL 连接失败 | 确认数据库服务已启动，连接信息配置正确 |