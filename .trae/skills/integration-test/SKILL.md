---
name: "integration-test"
description: "为项目编写全栈集成测试，覆盖 API 接口、数据库交互、外部服务调用链，并生成 Allure 测试报告。Invoke when user says /integration-test or asks to write/run integration tests."
---

# Integration Test — 集成测试

用于为项目编写 **全栈集成测试**，覆盖 **API 接口层、数据库交互层、外部服务调用链** 的集成正确性，并使用 **Allure** 生成可视化测试报告。

## 何时调用

- 用户说「编写集成测试」「运行集成测试」「/integration-test」等
- 需要验证多个模块之间的协作是否正确
- 需要验证 API 端点在真实（或容器化）环境下的行为
- 需要验证数据库读写、RAG 检索等数据流是否正常
- 用户要求生成集成测试报告

## 测试编写规范

### 1. 测试文件结构

所有测试文件统一放在项目根目录的 `tests/integration/` 下，按模块组织：

```
tests/
  integration/
    ├── conftest.py              # 共享 fixtures（测试容器、数据库连接等）
    ├── test_api/
    │   ├── test_health.py       # 健康检查端点
    │   ├── test_task_routes.py  # 任务路由
    │   └── test_mcp_server.py   # MCP 协议接口
    ├── test_database/
    │   ├── test_postgres_store.py    # PostgreSQL 存储
    │   └── test_vector_store.py      # 向量存储
    ├── test_rag/
    │   ├── test_rag_pipeline.py       # RAG 检索完整流程
    │   └── test_embedding_service.py  # 嵌入服务集成
    └── test_workflow/
        ├── test_crew_execution.py     # CrewAI 执行流程
        └── test_full_generation.py    # 短剧生成完整流程
```

### 2. 测试环境要求

所有集成测试应支持 **两种运行模式**：

#### 模式 A：使用 Testcontainers（推荐 CI/CD）

```python
import pytest
from testcontainers.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer

@pytest.fixture(scope="session")
def postgres_container():
    """启动 PostgreSQL 测试容器（含 pgvector）"""
    with PostgresContainer("pgvector/pgvector:pg16") as pg:
        yield pg

@pytest.fixture(scope="session")
def db_session(postgres_container):
    """使用测试容器创建数据库连接"""
    connection_string = postgres_container.get_connection_url()
    # 初始化数据库连接
    ...
    yield session
```

#### 模式 B：使用现有 Docker 服务（本地开发）

```python
@pytest.fixture(scope="session")
def db_connection():
    """连接本地 Docker 启动的 PostgreSQL 服务"""
    # 从环境变量读取连接信息
    # 使用 .env 或 pytest.ini 中的配置
    ...
    yield connection
```

### 3. 测试用例设计

```python
import pytest
import allure
from fastapi.testclient import TestClient
from app.main import app

@allure.epic("集成测试")
@allure.feature("API 接口")
class TestAPIEndpoints:

    @allure.story("健康检查")
    @pytest.mark.integration
    def test_health_endpoint(self, db_connection):
        """健康检查接口应返回数据库连接状态"""
        with TestClient(app) as client:
            response = client.get("/health")
            assert response.status_code == 200
            assert response.json()["status"] == "ok"
            assert response.json()["database"] == "connected"

    @allure.story("任务创建与执行")
    @pytest.mark.integration
    def test_create_and_execute_task(self, db_connection, mock_llm):
        """创建任务后应能完整执行并返回结果"""
        with TestClient(app) as client:
            # 创建任务
            create_resp = client.post("/api/tasks", json={
                "type": "shortplay",
                "params": {"theme": "古风仙侠"}
            })
            assert create_resp.status_code == 201
            task_id = create_resp.json()["task_id"]

            # 查询任务状态
            status_resp = client.get(f"/api/tasks/{task_id}")
            assert status_resp.status_code == 200
            assert status_resp.json()["status"] in ["pending", "running", "completed"]

    @allure.story("数据库交互")
    @pytest.mark.integration
    def test_knowledge_base_retrieval(self, db_connection):
        """知识库检索应返回正确结果"""
        # 插入测试数据
        # 执行检索
        # 验证结果
        ...
```

### 4. 测试覆盖范围

| 测试层级 | 覆盖内容 | 测试重点 |
|---------|---------|---------|
| **API 层** | FastAPI 路由、MCP 协议端点 | 请求/响应格式、状态码、鉴权、错误处理 |
| **数据库层** | PostgreSQL 读写、向量存储 CRUD | 数据持久化、事务回滚、连接池、查询性能 |
| **RAG 层** | 嵌入生成、向量检索、检索增强生成 | 召回率、排序正确性、端到端响应质量 |
| **工作流层** | CrewAI Agent 协作、任务编排 | 角色分配、任务依赖、执行结果完整性 |

### 5. 数据隔离策略

- 每个测试用例独立的事务，测试结束后回滚
- 使用独立的测试数据库 schema 或数据库
- 测试数据使用 fixtures 创建和清理

```python
@pytest.fixture
def test_data(db_session):
    """创建测试数据，测试结束后自动清理"""
    # 插入测试数据
    item = db_session.query(...).first()
    yield item
    # 回滚
    db_session.rollback()
```

## 运行测试

### 基本运行

```bash
# 运行所有集成测试
pytest tests/integration/ -v

# 运行指定模块
pytest tests/integration/test_api/ -v

# 运行带标记的测试
pytest tests/integration/ -v -m integration
```

### 指定运行模式

```bash
# 使用 Testcontainers（需要 Docker）
TEST_MODE=container pytest tests/integration/ -v

# 使用本地服务
TEST_MODE=local pytest tests/integration/ -v
```

### 生成 Allure 报告

```bash
# 运行测试并收集 Allure 结果
pytest tests/integration/ --alluredir=reports/allure-results-integration

# 生成 Allure HTML 报告
allure generate reports/allure-results-integration -o reports/allure-report-integration --clean

# 打开报告
allure open reports/allure-report-integration
```

## 验证标准

执行完成后检查以下内容：

1. ✅ API 端点测试全部通过（每个端点至少一个正常 + 一个异常用例）
2. ✅ 数据库读写测试通过（CRUD 操作、事务回滚验证）
3. ✅ RAG 检索流程通过（嵌入生成 + 向量检索 + 结果排序）
4. ✅ 工作流执行测试通过（Agent 协作、任务链完整）
5. ✅ Allure 集成测试报告生成成功
6. ✅ 测试数据无残留（数据库保持干净状态）

## 依赖安装

```bash
pip install pytest pytest-cov allure-pytest httpx testcontainers
# 如果使用 Testcontainers 需要 Docker
# 确保 Docker Desktop 正在运行
```