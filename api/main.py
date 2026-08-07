"""
FastAPI 应用入口

路由挂载、全局异常处理、CORS 跨域、健康检查、MCP 端点。
"""

import json
import time
import uuid
from typing import Any, Dict

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.routers import crawler, videos, analysis, knowledge, pdf, report, chat, workflow, documents
from database.session import init_db
from utils.config import settings
from utils.logger import logger

# ====================================================================
# 应用初始化
# ====================================================================

app = FastAPI(
    title="抖音多智能体内容聚合系统",
    version="1.0.0",
    description="基于 LangGraph + LangSmith 的多智能体研报生成系统",
)

# ====================================================================
# 中间件
# ====================================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    """为每个请求注入 request_id，全链路透传"""
    request_id = request.headers.get("X-Request-ID", f"req-{uuid.uuid4().hex[:12]}")
    request.state.request_id = request_id

    start = time.time()
    response = await call_next(request)
    elapsed = int((time.time() - start) * 1000)

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Response-Time-MS"] = str(elapsed)
    return response


# ====================================================================
# 路由挂载
# ====================================================================

app.include_router(crawler.router, prefix="/api")
app.include_router(videos.router, prefix="/api")
app.include_router(analysis.router, prefix="/api")
app.include_router(knowledge.router, prefix="/api")
app.include_router(pdf.router, prefix="/api")
app.include_router(report.router)  # /api/v1/report/*
app.include_router(chat.router)    # /api/v1/chat/*
app.include_router(workflow.router, prefix="/api")
app.include_router(documents.router)  # /api/v1/documents/*

# ====================================================================
# MCP 端点
# ====================================================================


@app.post("/mcp")
async def mcp_endpoint(request: Request):
    """MCP 协议端点（JSON-RPC 2.0）

    接收标准 JSON-RPC 2.0 请求，返回标准响应。
    支持 initialize、tools/list、tools/call 方法。
    """
    from mcp.server import mcp_server

    body = await request.body()
    raw = body.decode("utf-8")
    resp = mcp_server.handle_request(raw)
    return JSONResponse(content=json.loads(resp))


# ====================================================================
# 全局异常处理
# ====================================================================


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """全局异常捕获，返回统一错误格式"""
    request_id = getattr(request.state, "request_id", "unknown")
    logger.error(f"[API] 未捕获异常 | request_id={request_id} | error={exc}")
    return JSONResponse(
        status_code=500,
        content={
            "code": -1,
            "message": f"服务器内部错误: {exc}",
            "request_id": request_id,
            "data": None,
        },
    )


# ====================================================================
# 启动事件
# ====================================================================


@app.on_event("startup")
async def startup_event():
    try:
        init_db()
        logger.info("数据库初始化完成")
    except Exception as e:
        logger.error(f"数据库初始化失败: {e}")


# ====================================================================
# 基础路由
# ====================================================================


@app.get("/")
async def root():
    return {
        "name": "抖音多智能体内容聚合系统",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "healthy", "timestamp": time.time()}