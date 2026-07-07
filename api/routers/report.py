"""
研报生成 API 路由

提供同步和流式两种研报生成接口，底层调用 ReportAgent。
"""

import json
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.dependencies import get_api_key
from utils.logger import logger

# ---- 延迟导入（避免模型在 import 时加载） ----
_report_agent = None


def _get_agent():
    global _report_agent
    if _report_agent is None:
        from workflow.report_agent import ReportAgent
        _report_agent = ReportAgent()
    return _report_agent


router = APIRouter(prefix="/api/v1/report", tags=["研报生成"])


# ====================================================================
# Pydantic 请求/响应模型
# ====================================================================

class ReportGenerateRequest(BaseModel):
    """研报生成请求"""
    keyword: str = Field(..., description="搜索关键词或抖音号", min_length=1, max_length=200)
    url: str = Field(default="", description="抖音视频 URL（可选）")
    request_id: Optional[str] = Field(default=None, description="请求ID（可选，自动生成）")


class ReportResponse(BaseModel):
    """统一响应格式"""
    code: int = Field(default=0, description="状态码：0=成功，非0=错误")
    message: str = Field(default="success", description="状态描述")
    request_id: str = Field(default="", description="请求ID，全链路透传")
    data: Optional[Dict[str, Any]] = Field(default=None, description="响应数据")


def _success(data: Any = None, request_id: str = "") -> ReportResponse:
    return ReportResponse(code=0, message="success", request_id=request_id, data=data)


def _error(message: str, code: int = -1, request_id: str = "") -> ReportResponse:
    return ReportResponse(code=code, message=message, request_id=request_id, data=None)


# ====================================================================
# 同步接口
# ====================================================================

@router.post("/generate", response_model=ReportResponse)
async def generate_report(
    req: ReportGenerateRequest,
    request: Request,
    api_key: str = Depends(get_api_key),
):
    """同步生成研报

    接收关键词/抖音号，返回完整研报结果。
    """
    rid = req.request_id or f"gen-{uuid.uuid4().hex[:12]}"
    logger.info(f"[API] generate_report | request_id={rid} | keyword={req.keyword}")

    try:
        agent = _get_agent()
        result = agent.run(
            url=req.url,
            douyin_id=req.keyword,
            request_id=rid,
        )

        logger.info(f"[API] generate_report 完成 | request_id={rid} | has_data={result.get('has_data')}")
        return _success(data=result, request_id=rid)

    except Exception as e:
        logger.error(f"[API] generate_report 失败 | request_id={rid} | error={e}")
        return _error(message=f"研报生成失败: {e}", request_id=rid)


# ====================================================================
# SSE 流式接口
# ====================================================================

@router.get("/stream")
async def stream_report(
    request: Request,
    keyword: str = Query(..., description="搜索关键词或抖音号"),
    url: str = Query("", description="抖音视频 URL（可选）"),
    request_id: Optional[str] = Query(None, description="请求ID（可选）"),
    api_key: str = Depends(get_api_key),
):
    """SSE 流式生成研报

    逐节点推送中间状态，最终推送完整报告。
    使用 Server-Sent Events 协议。
    """
    rid = request_id or f"stream-{uuid.uuid4().hex[:12]}"
    logger.info(f"[API] stream_report | request_id={rid} | keyword={keyword}")

    agent = _get_agent()

    async def event_generator():
        async for event in agent.stream_run(
            url=url,
            douyin_id=keyword,
            request_id=rid,
        ):
            # 检查客户端是否断开
            if await request.is_disconnected():
                logger.warning(f"[API] stream_report 客户端断开 | request_id={rid}")
                break
            yield event.to_sse()

        # 发送结束标记
        yield f"data: {json.dumps({'event': 'stream_end', 'request_id': rid}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Request-ID": rid,
        },
    )


# ====================================================================
# 快速测试接口（GET 形式，方便 curl 验证）
# ====================================================================

@router.get("/generate")
async def generate_report_get(
    request: Request,
    keyword: str = Query(..., description="搜索关键词或抖音号"),
    url: str = Query("", description="抖音视频 URL（可选）"),
    request_id: Optional[str] = Query(None, description="请求ID（可选）"),
    api_key: str = Depends(get_api_key),
):
    """GET 形式的同步研报生成（方便 curl 调试）"""
    rid = request_id or f"gen-{uuid.uuid4().hex[:12]}"
    logger.info(f"[API] generate_report(GET) | request_id={rid} | keyword={keyword}")

    try:
        agent = _get_agent()
        result = agent.run(
            url=url,
            douyin_id=keyword,
            request_id=rid,
        )
        return _success(data=result, request_id=rid)
    except Exception as e:
        logger.error(f"[API] generate_report(GET) 失败 | request_id={rid} | error={e}")
        return _error(message=f"研报生成失败: {e}", request_id=rid)