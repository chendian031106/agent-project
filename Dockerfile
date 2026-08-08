# syntax=docker/dockerfile:1

# ============================================================
# Builder stage — 在隔离 venv 中安装 Python 依赖
# ============================================================
FROM python:3.11-slim AS builder
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --upgrade pip && \
    /opt/venv/bin/pip install -r requirements.txt

# ============================================================
# Runtime stage — 精简运行时镜像
# ============================================================
FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# 运行时系统库：
#   - tesseract-ocr      : pytesseract (OCR)
#   - libgl/libglib 等   : EasyOCR / OpenCV 依赖
#   - Playwright 浏览器依赖（通过 --with-deps 安装）
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    tesseract-ocr \
    libgl1 libglib2.0-0 libsm6 libxext6 libxrender1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

# 安装 Playwright Chromium（抖音爬虫依赖）。
# 若不在容器内运行爬虫，可删除此行以减小镜像体积、加快构建。
RUN playwright install --with-deps chromium

# 复制应用代码（受 .dockerignore 约束，已排除 venv/data/.env 等）
COPY . .

EXPOSE 8000 8501

# FastAPI 健康检查端点已在 /health 提供
HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# 默认启动 FastAPI 服务；部署 Streamlit UI 时覆盖 command。
CMD ["python", "run_api.py"]
