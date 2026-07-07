"""
统一对话 API 路由

基于意图识别 + 路由工作流，对外提供统一的聊天入口。
自动识别用户意图并路由到对应业务流程。
"""

import json
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.dependencies import get_api_key
from utils.logger import logger

# ---- 延迟导入 ----
_intent_router = None


def _get_router():
    global _intent_router
    if _intent_router is None:
        from workflow.intent_router import IntentRouter
        _intent_router = IntentRouter()
    return _intent_router


router = APIRouter(prefix="/api/v1/chat", tags=["统一对话"])


# ====================================================================
# Pydantic 请求/响应模型
# ====================================================================

class ChatRequest(BaseModel):
    """对话请求"""
    message: str = Field(..., description="用户输入消息", min_length=1, max_length=2000)
    request_id: Optional[str] = Field(default=None, description="请求ID（可选）")


class ChatResponse(BaseModel):
    """对话响应"""
    code: int = Field(default=0, description="状态码：0=成功，非0=错误")
    message: str = Field(default="success", description="状态描述")
    request_id: str = Field(default="", description="请求ID")
    data: Optional[Dict[str, Any]] = Field(default=None, description="响应数据")


def _success(data: Any = None, request_id: str = "") -> ChatResponse:
    return ChatResponse(code=0, message="success", request_id=request_id, data=data)


def _error(msg: str, code: int = -1, request_id: str = "") -> ChatResponse:
    return ChatResponse(code=code, message=msg, request_id=request_id, data=None)


# ====================================================================
# 对话接口
# ====================================================================

@router.post("/send", response_model=ChatResponse)
async def chat_send(
    req: ChatRequest,
    request: Request,
    api_key: str = Depends(get_api_key),
):
    """统一对话入口

    自动识别用户意图并路由到对应业务流程（爬虫 / 检索问答 / 研报生成）。
    低置信度时返回追问提示。
    """
    rid = req.request_id or f"chat-{uuid.uuid4().hex[:12]}"
    logger.info(f"[API] chat_send | request_id={rid} | message='{req.message[:60]}...'")

    try:
        router = _get_router()
        result = router.run(user_input=req.message, request_id=rid)

        route = result.get("route_action", "fallback")
        intent = result.get("intent", "unknown")
        logger.info(f"[API] chat_send 完成 | request_id={rid} | route={route} | intent={intent}")

        return _success(data=result, request_id=rid)

    except Exception as e:
        logger.error(f"[API] chat_send 失败 | request_id={rid} | error={e}")
        return _error(msg=f"处理失败: {e}", request_id=rid)


@router.get("/send")
async def chat_send_get(
    request: Request,
    message: str = Query(..., description="用户输入消息"),
    request_id: Optional[str] = Query(None, description="请求ID（可选）"),
    api_key: str = Depends(get_api_key),
):
    """GET 形式的对话接口（方便 curl 调试）"""
    rid = request_id or f"chat-{uuid.uuid4().hex[:12]}"
    logger.info(f"[API] chat_send GET | request_id={rid} | message='{message[:60]}...'")

    try:
        router = _get_router()
        result = router.run(user_input=message, request_id=rid)
        return _success(data=result, request_id=rid)
    except Exception as e:
        logger.error(f"[API] chat_send GET 失败 | request_id={rid} | error={e}")
        return _error(msg=f"处理失败: {e}", request_id=rid)


@router.get("/stream")
async def chat_stream(
    request: Request,
    message: str = Query(..., description="用户输入消息"),
    request_id: Optional[str] = Query(None, description="请求ID（可选）"),
    api_key: str = Depends(get_api_key),
):
    """SSE 流式对话接口

    逐步推送：意图分类结果 → 路由决策 → 执行过程 → 最终结果
    """
    rid = request_id or f"chat-stream-{uuid.uuid4().hex[:12]}"
    logger.info(f"[API] chat_stream | request_id={rid} | message='{message[:60]}...'")

    router = _get_router()

    async def event_generator():
        async for event in router.stream_run(user_input=message, request_id=rid):
            if await request.is_disconnected():
                break
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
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