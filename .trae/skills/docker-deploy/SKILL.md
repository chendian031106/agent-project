---
name: "docker-deploy"
description: "Docker 容器化部署工具：自动生成/修改 Dockerfile 和 docker-compose.yml，执行镜像构建、容器启停、日志查看。Invoke when user says /docker-deploy or asks to Dockerize/deploy/containerize the project."
---

# Docker Deploy — Docker 容器化部署工具

自动完成 Agent 项目的 **容器化打包** 与 **多容器编排部署**，包括自动生成/修改 Dockerfile、docker-compose.yml，执行镜像构建、容器启停、日志查看，以及根据项目依赖智能生成容器编排配置。

## 何时调用

- 用户说「容器化部署」「Docker 打包」「生成 Dockerfile」「/docker-deploy」等
- 需要为项目创建或修改 Docker 构建配置
- 需要启动/停止/重启容器服务
- 需要查看容器运行日志或状态
- 需要新增服务容器（如向量数据库、缓存等）

## 工作流程

```
分析项目依赖 → 生成/修改 Dockerfile → 生成 docker-compose.yml → 构建镜像 → 启动容器 → 验证服务
```

---

## 一、分析项目依赖

在执行任何操作前，先分析项目根目录下的关键文件，确定项目技术栈和依赖关系：

### 自动检测项

| 检测文件 | 推断内容 |
|---------|---------|
| `requirements.txt` | Python 主项目依赖 |
| `requirements.web.txt` | 前端额外依赖 |
| `app/main.py` | FastAPI 应用入口 |
| `app/streamlit/main.py` | Streamlit 前端入口 |
| `pyproject.toml` / `setup.py` | 项目元数据和构建配置 |
| `.env` / `.env.example` | 环境变量配置 |
| `package.json` | 前端 Node.js 依赖（如有） |

### 依赖分析结果输出

基于检测结果，确定需要构建的服务容器：

```
项目: {project_name}
技术栈: {tech_stack}
依赖项:
  - {dependency_1}
  - {dependency_2}
容器规划:
  [1] {service_1}
  [2] {service_2}
```

---

## 二、生成/修改 Dockerfile

### 2.1 Dockerfile 生成规范

根据服务类型选择合适的 Dockerfile 模板：

```dockerfile
# =============================================================================
#  Dockerfile — 由 docker-deploy skill 自动生成
#  服务: {service_name}
#  基础镜像: {base_image}
#  生成时间: {timestamp}
# =============================================================================

FROM {base_image}

LABEL maintainer="Project Team"
LABEL description="{service_description}"

# ── 构建参数 ──
ARG PIP_MIRROR=https://mirrors.aliyun.com/pypi/simple/

# ── Layer 1: 系统依赖 ──
RUN apt-get update && apt-get install -y --no-install-recommends \
    {system_packages} \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -r appuser \
    && useradd -r -g appuser -d /app -s /bin/bash appuser

# ── Layer 2: pip 依赖 ──
WORKDIR /app
COPY {requirements_file} .
RUN pip install --no-cache-dir --index-url ${PIP_MIRROR} -r {requirements_file}

# ── Layer 3: 项目代码 ──
COPY --chown=appuser:appuser {code_path} .

# ── Layer 4: 启动配置 ──
RUN mkdir -p {data_dir} && chown -R appuser:appuser {data_dir}

USER appuser

EXPOSE {port}

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -sf http://localhost:{port}/health || exit 1

ENTRYPOINT ["{entrypoint_script}"]
```

### 2.2 多阶段构建（可选）

当需要减小最终镜像体积时，使用多阶段构建：

```dockerfile
# =============================================================================
#  Stage 1: 构建阶段
# =============================================================================
FROM python:3.12-slim AS builder

COPY requirements.txt .
RUN pip install --user --no-cache-dir -r requirements.txt

# =============================================================================
#  Stage 2: 运行阶段
# =============================================================================
FROM python:3.12-slim AS runtime

COPY --from=builder /root/.local /root/.local
COPY --chown=appuser:appuser . .

ENV PATH=/root/.local/bin:$PATH
EXPOSE 8000
ENTRYPOINT ["/app/start-api.sh"]
```

### 2.3 修改现有 Dockerfile

当需要修改现有 Dockerfile 时，遵循以下原则：

- **保留原有分层结构**，只修改目标部分
- **追加新依赖**到对应的 Layer 中
- 如需新增服务，创建新的 `Dockerfile.{service}` 文件
- 修改后执行 `docker build` 验证构建成功

---

## 三、生成/修改 docker-compose.yml

### 3.1 Compose 编排规范

根据项目依赖分析结果，自动生成完整的 docker-compose.yml：

```yaml
# =============================================================================
#  docker-compose.yml — 由 docker-deploy skill 自动生成
#  项目: {project_name}
#  生成时间: {timestamp}
# =============================================================================

networks:
  {network_name}:
    driver: bridge
    ipam:
      config:
        - subnet: 172.20.0.0/16

volumes:
  postgres-data:
    driver: local
  minio-data:
    driver: local
  media-output:
    driver: local
  {additional_volumes}

services:

  # ── PostgreSQL 数据库（含 pgvector 向量扩展） ──
  postgres-db:
    image: {postgres_image}
    container_name: {project}-postgres
    restart: always
    networks:
      - {network_name}
    volumes:
      - postgres-data:/var/lib/postgresql/data
      - ./db/init.sql:/docker-entrypoint-initdb.d/init.sql:ro
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-postgres}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-postgres}
      POSTGRES_DB: ${POSTGRES_DB:-shortplay}
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-postgres}"]
      interval: 10s
      timeout: 5s
      retries: 5

  # ── MinIO 对象存储 ──
  minio-storage:
    image: minio/minio:latest
    container_name: {project}-minio
    restart: always
    networks:
      - {network_name}
    volumes:
      - minio-data:/data
    environment:
      MINIO_ROOT_USER: ${MINIO_ROOT_USER:-minioadmin}
      MINIO_ROOT_PASSWORD: ${MINIO_ROOT_PASSWORD:-minioadmin123}
    command: server /data --console-address ":9001"
    ports:
      - "9000:9000"
      - "9001:9001"
    healthcheck:
      test: ["CMD", "curl", "-sf", "http://localhost:9000/minio/health/live"]
      interval: 10s
      timeout: 5s
      retries: 3

  # ── FastAPI 后端 ──
  api-server:
    build:
      context: .
      dockerfile: Dockerfile.api
    image: {project}-api:latest
    container_name: {project}-api
    restart: always
    networks:
      - {network_name}
    depends_on:
      postgres-db:
        condition: service_healthy
      minio-storage:
        condition: service_healthy
    volumes:
      - media-output:/app/outputs
    env_file:
      - .env
    environment:
      POSTGRES_HOST: postgres-db
      MINIO_ENDPOINT: http://minio-storage:9000
    ports:
      - "8000:8000"

  # ── Streamlit 前端 ──
  streamlit-web:
    build:
      context: .
      dockerfile: Dockerfile.web
    image: {project}-web:latest
    container_name: {project}-web
    restart: always
    networks:
      - {network_name}
    depends_on:
      - api-server
    env_file:
      - .env
    environment:
      API_BASE_URL: http://api-server:8000
    ports:
      - "8501:8501"
```

### 3.2 新增服务容器

当需要新增向量数据库或其他服务时，在 Compose 中添加对应的 service 定义：

```yaml
  # ── 向量数据库 ──
  {vector_db_name}:
    image: {vector_db_image}
    container_name: {project}-{vector_db_name}
    restart: always
    networks:
      - {network_name}
    volumes:
      - {vector_db_data}:/data
    environment:
      {env_config}
    ports:
      - "{port}:{port}"
    healthcheck:
      test: ["CMD", "curl", "-sf", "http://localhost:{port}/health"]
      interval: 10s
      timeout: 5s
      retries: 3
```

### 3.3 修改现有 Compose

修改现有 docker-compose.yml 时：

- 保留原有结构和注释
- 只修改目标 service 或新增 service
- 确保网络和卷引用正确
- 检查 `depends_on` 依赖链完整性

---

## 四、镜像构建

```bash
# 构建所有服务
docker-compose build

# 构建单个服务
docker-compose build api-server

# 构建并指定构建参数
docker-compose build --build-arg PIP_MIRROR=https://pypi.org/simple/ api-server

# 使用 Docker BuildKit 加速构建
DOCKER_BUILDKIT=1 docker-compose build

# 查看镜像列表
docker images | grep {project}
```

---

## 五、容器启停管理

### 启动服务

```bash
# 启动所有服务（后台）
docker-compose up -d

# 启动指定服务
docker-compose up -d postgres-db minio-storage

# 启动并查看日志（前台）
docker-compose up api-server

# 启动时重建镜像
docker-compose up -d --build
```

### 停止服务

```bash
# 停止所有服务
docker-compose down

# 停止并删除卷（谨慎使用，会丢失数据）
docker-compose down -v

# 停止指定服务
docker-compose stop api-server
```

### 重启服务

```bash
# 重启所有服务
docker-compose restart

# 重启指定服务
docker-compose restart api-server
```

### 查看服务状态

```bash
# 查看所有容器状态
docker-compose ps

# 查看容器资源使用
docker stats

# 查看容器详细信息
docker inspect {project}-api
```

---

## 六、日志查看

```bash
# 查看所有服务日志
docker-compose logs

# 查看指定服务日志
docker-compose logs api-server

# 实时跟踪日志
docker-compose logs -f api-server

# 查看最近 N 行日志
docker-compose logs --tail=100 api-server

# 查看带时间戳的日志
docker-compose logs -t api-server

# 导出日志到文件
docker-compose logs api-server > logs/api-server.log
```

---

## 七、服务健康验证

### 构建验证

```bash
# 构建完成后验证镜像存在
docker images | grep {project}

# 检查镜像大小
docker image inspect {project}-api:latest --format '{{.Size}}'
```

### 启动验证

```bash
# 等待所有服务健康
docker-compose ps

# 健康检查 API
curl http://localhost:8000/health

# 检查前端访问
curl -s -o /dev/null -w "%{http_code}" http://localhost:8501
```

### 网络连通性验证

```bash
# 进入容器测试网络
docker exec -it {project}-api curl -sf http://postgres-db:5432

# 检查容器间 DNS 解析
docker exec {project}-api ping -c 2 postgres-db
```

---

## 八、常见操作组合

### 完整部署流程

```bash
# 1. 分析依赖 → 生成配置
# 2. 构建镜像
docker-compose build

# 3. 启动基础设施（数据库 + 存储）
docker-compose up -d postgres-db minio-storage

# 4. 等待基础设施就绪
docker-compose logs -f postgres-db
# 等待 HEALTHY 状态出现

# 5. 启动应用服务
docker-compose up -d api-server streamlit-web

# 6. 验证
docker-compose ps
curl http://localhost:8000/health
```

### 零停机更新

```bash
# 更新代码后重新构建并滚动重启
docker-compose build api-server
docker-compose up -d --no-deps api-server
```

### 清理操作

```bash
# 停止并删除所有容器
docker-compose down

# 清理未使用的镜像
docker image prune -a -f

# 清理所有未使用的 Docker 资源
docker system prune -a -f --volumes
```

---

## 验证标准

执行完成后检查以下内容：

1. ✅ Dockerfile 语法正确，构建无错误
2. ✅ docker-compose.yml 格式合法，`docker-compose config` 通过
3. ✅ 所有容器成功启动并进入健康状态
4. ✅ 后端 API 健康检查返回 `{"status":"ok"}`
5. ✅ 前端页面可正常访问
6. ✅ 容器间网络通信正常（API 可连接数据库）
7. ✅ 日志无异常错误

## 依赖安装

```bash
# 确保 Docker 和 Docker Compose 已安装
docker --version
docker-compose --version
```