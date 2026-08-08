"""
意图路由工作流 — LangGraph StateGraph

基于意图识别结果进行条件分支路由：
  置信度 > 0.85   → 直接执行业务流程（爬虫 / 检索问答 / 报告生成）
  0.5 ≤ 置信度 ≤ 0.85 → 向用户澄清追问
  置信度 < 0.5   → 进入降级兜底链路

所有节点调用均受断路器保护，超时自动降级。
"""

import json
import time
import uuid
from enum import Enum
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple, TypedDict

from langgraph.graph import END, START, StateGraph

from tools.degradation import safe_call, safe_async_call, degraded_response
from tools.intent_classifier import IntentType, classify_intent
from utils.logger import logger

from workflow.report_agent import ReportAgent, WorkflowEvent, EventType


# ====================================================================
# 状态定义
# ====================================================================

class IntentState(TypedDict):
    """意图路由工作流状态"""

    # 输入
    user_input: str                # 用户原始输入
    request_id: str                # 请求ID

    # 意图识别阶段
    intent: str                    # 识别出的意图
    confidence: float              # 置信度 0~1
    clarification_question: str    # 追问问题
    entities: Dict[str, Any]       # 提取的实体

    # 路由决策
    route_action: str              # 路由决策: execute / clarify / fallback

    # 执行结果
    result: Dict[str, Any]         # 最终结果
    degraded: bool                 # 是否降级执行
    error: Optional[str]           # 错误信息


# ====================================================================
# 节点函数
# ====================================================================

def _classify_intent_node(state: IntentState) -> dict:
    """节点1：意图分类"""
    user_input = state.get("user_input", "")
    logger.info(f"[IntentRouter] 节点: classify_intent | input='{user_input[:60]}...'")

    success, result = safe_call(
        classify_intent,
        fallback=None,
        breaker_name="intent_classifier",
        log_prefix="IntentRouter.classify_intent",
        user_input=user_input,
    )

    if not success or result is None:
        # 降级：返回 unknown 意图
        return {
            "intent": IntentType.UNKNOWN.value,
            "confidence": 0.0,
            "clarification_question": "系统正在忙，请稍后再试。",
            "entities": {},
        }

    return {
        "intent": result.intent.value,
        "confidence": result.confidence,
        "clarification_question": result.clarification_question,
        "entities": result.entities,
        "route_action": _decide_route(result.confidence, result.intent.value),
    }


def _decide_route(confidence: float, intent: str) -> str:
    """根据置信度和意图决定路由"""
    if confidence > 0.85 and intent != IntentType.UNKNOWN.value:
        return "execute"
    elif 0.5 <= confidence <= 0.85:
        return "clarify"
    else:
        return "fallback"


# ---- 执行节点 ----

def _execute_crawl(state: IntentState) -> dict:
    """执行爬虫任务：根据视频 URL 下载音频"""
    entities = state.get("entities", {})
    video_url = entities.get("url", state.get("user_input", ""))
    logger.info(f"[IntentRouter] 执行爬虫 | url={video_url[:80]}")

    from tools.douyin_crawler import download_video_audio

    success, result = safe_call(
        download_video_audio.invoke,
        args=({"video_url": video_url},),
        fallback={"success": False, "audio_path": "", "error": "爬虫服务降级"},
        breaker_name="crawler",
        log_prefix="IntentRouter.crawl",
    )

    return {
        "result": {
            "type": "crawl_result",
            "success": success,
            "data": result,
            "message": "视频音频提取完成" if success else "爬虫服务暂时不可用，已降级",
        },
        "degraded": not success,
    }


def _execute_rag(state: IntentState) -> dict:
    """执行知识库检索问答（带答案溯源）

    使用 rag_agent（LangChain Agent）进行检索并生成带有来源引用的回答。
    """
    entities = state.get("entities", {})
    keyword = entities.get("keyword", state.get("user_input", ""))
    logger.info(f"[IntentRouter] 执行 RAG 检索 | keyword={keyword}")

    from agents.rag_agent import rag_agent

    success, result = safe_call(
        rag_agent.invoke,
        args=({"input": keyword},),
        fallback={
            "success": False,
            "data": [],
            "answer": f"知识库暂时无法检索「{keyword}」相关内容。",
        },
        breaker_name="rag_engine",
        log_prefix="IntentRouter.rag",
    )

    if success and isinstance(result, dict):
        # AgentExecutor 返回格式：{input, output, intermediate_steps, ...}
        answer = result.get("output", "知识库检索完成，但未生成有效回答。")

        # 从 intermediate_steps 中提取原始搜索结果
        search_data = []
        steps = result.get("intermediate_steps", [])
        for step in steps:
            action, observation = step[0], step[1]
            if hasattr(action, "tool") and action.tool == "search_knowledge":
                try:
                    parsed = json.loads(observation) if isinstance(observation, str) else observation
                    if isinstance(parsed, dict) and parsed.get("success"):
                        search_data = parsed.get("data", [])
                except (json.JSONDecodeError, TypeError, AttributeError):
                    pass
    else:
        answer = result.get("answer", "知识库检索服务暂时不可用。") if isinstance(result, dict) else "检索失败。"
        search_data = []

    return {
        "result": {
            "type": "rag_result",
            "success": success,
            "data": search_data,
            "answer": answer,
            "message": "知识库检索完成" if success else "知识库服务暂时不可用，已降级",
        },
        "degraded": not success,
    }


def _execute_report(state: IntentState) -> dict:
    """执行研报生成"""
    entities = state.get("entities", {})
    keyword = entities.get("keyword", state.get("user_input", ""))
    logger.info(f"[IntentRouter] 执行研报生成 | keyword={keyword}")

    try:
        agent = ReportAgent()
        result = agent.run(keyword=keyword, request_id=state.get("request_id", ""))
        return {
            "result": {
                "type": "report_result",
                "success": result.get("success", False),
                "data": result,
                "has_data": result.get("has_data", False),
                "message": result.get("message", "研报生成完成"),
                "report_path": result.get("report_path", ""),
                "summary": result.get("summary", ""),
            },
            "degraded": not result.get("success", False),
        }
    except Exception as e:
        logger.error(f"[IntentRouter] 研报生成失败: {e}")
        return {
            "result": {
                "type": "report_result",
                "success": False,
                "data": {},
                "has_data": False,
                "message": "研报生成服务暂时不可用，请稍后再试。",
            },
            "degraded": True,
        }


# ---- 澄清节点 ----

def _clarify_node(state: IntentState) -> dict:
    """向用户澄清意图"""
    question = state.get("clarification_question", "你是想爬视频还是查询视频内容？")
    logger.info(f"[IntentRouter] 需澄清: {question}")

    return {
        "result": {
            "type": "clarification",
            "success": True,
            "question": question,
            "original_input": state.get("user_input", ""),
            "message": "需要用户进一步确认意图",
        },
        "degraded": False,
    }


# ---- 降级节点 ----

def _fallback_node(state: IntentState) -> dict:
    """降级兜底处理"""
    logger.info("[IntentRouter] 降级兜底: 无法识别意图")

    return {
        "result": {
            "type": "fallback",
            "success": True,
            "message": "未能识别您的意图，已降级为通用回复。",
            "response": "你好！我可以帮你做这些事情：\n1. 爬取抖音账号的最新视频\n2. 查询知识库中已有的视频内容\n3. 生成视频分析报告\n请告诉我具体的抖音号或关键词。",
            "original_input": state.get("user_input", ""),
        },
        "degraded": False,
    }


# ====================================================================
# 条件路由函数
# ====================================================================

def _route_after_classify(state: IntentState) -> str:
    """分类后路由"""
    action = state.get("route_action", "fallback")
    intent = state.get("intent", "unknown")

    if action == "execute":
        # 根据意图路由到具体执行节点
        if intent == IntentType.CRAWL_VIDEO.value:
            return "execute_crawl"
        elif intent == IntentType.QUERY_KNOWLEDGE.value:
            return "execute_rag"
        elif intent == IntentType.GENERATE_REPORT.value:
            return "execute_report"
        else:
            return "fallback"

    elif action == "clarify":
        return "clarify"

    else:
        return "fallback"


# ====================================================================
# 路由工作流类
# ====================================================================

class IntentRouter:
    """意图路由工作流

    根据用户输入自动识别意图并按条件分支路由到对应业务流程。
    所有外部调用均受断路器保护，超时自动降级。

    用法:
        router = IntentRouter()
        result = router.run("爬取 kon898 的最新视频")
    """

    def __init__(self):
        self.graph = self._build_graph()

    def _build_graph(self):
        workflow = StateGraph(IntentState)

        # 注册节点
        workflow.add_node("classify_intent", _classify_intent_node)
        workflow.add_node("execute_crawl", _execute_crawl)
        workflow.add_node("execute_rag", _execute_rag)
        workflow.add_node("execute_report", _execute_report)
        workflow.add_node("clarify", _clarify_node)
        workflow.add_node("fallback", _fallback_node)

        # START → classify_intent
        workflow.add_edge(START, "classify_intent")

        # 条件边：classify_intent → 执行 / 澄清 / 降级
        workflow.add_conditional_edges(
            "classify_intent",
            _route_after_classify,
            {
                "execute_crawl": "execute_crawl",
                "execute_rag": "execute_rag",
                "execute_report": "execute_report",
                "clarify": "clarify",
                "fallback": "fallback",
            },
        )

        # 所有执行节点 → END
        workflow.add_edge("execute_crawl", END)
        workflow.add_edge("execute_rag", END)
        workflow.add_edge("execute_report", END)
        workflow.add_edge("clarify", END)
        workflow.add_edge("fallback", END)

        return workflow.compile()

    # ---- 公开接口 ----

    def run(self, user_input: str, request_id: str = "") -> Dict[str, Any]:
        """同步运行意图路由

        Args:
            user_input: 用户原始输入
            request_id: 请求ID

        Returns:
            包含路由结果、执行结果和降解状态的字典
        """
        rid = request_id or f"intent-{uuid.uuid4().hex[:12]}"
        logger.info(f"[IntentRouter] 开始运行 | request_id={rid} | input='{user_input[:60]}...'")

        initial: IntentState = {
            "user_input": user_input,
            "request_id": rid,
            "intent": "",
            "confidence": 0.0,
            "clarification_question": "",
            "entities": {},
            "route_action": "",
            "result": {},
            "degraded": False,
            "error": None,
        }

        try:
            final = dict(self.graph.invoke(initial))
            result = final.get("result", {})
            degraded = final.get("degraded", False)

            logger.info(
                f"[IntentRouter] 完成 | request_id={rid} | "
                f"intent={final.get('intent')} | "
                f"confidence={final.get('confidence', 0):.2f} | "
                f"degraded={degraded}"
            )

            return {
                "success": result.get("success", True) if isinstance(result, dict) else True,
                "request_id": rid,
                "intent": final.get("intent", "unknown"),
                "confidence": final.get("confidence", 0.0),
                "route_action": final.get("route_action", "fallback"),
                "degraded": degraded,
                "result": result,
                "user_input": user_input,
            }

        except Exception as e:
            logger.error(f"[IntentRouter] 运行失败: {e}")
            return {
                "success": False,
                "request_id": rid,
                "intent": "unknown",
                "confidence": 0.0,
                "route_action": "fallback",
                "degraded": True,
                "result": {
                    "type": "error",
                    "success": False,
                    "message": f"系统处理异常，请稍后再试: {e}",
                },
                "user_input": user_input,
                "error": str(e),
            }

    async def stream_run(self, user_input: str, request_id: str = "") -> AsyncGenerator[Dict[str, Any], None]:
        """流式运行意图路由（异步生成器）

        逐步推送：意图分类结果 → 路由决策 → 执行过程 → 最终结果
        """
        rid = request_id or f"intent-{uuid.uuid4().hex[:12]}"
        logger.info(f"[IntentRouter] 流式开始 | request_id={rid}")

        # 1. 推送开始
        yield {
            "event": "router_start",
            "request_id": rid,
            "user_input": user_input,
        }

        # 2. 意图分类
        yield {"event": "classify_start", "request_id": rid}
        success, result = safe_call(
            classify_intent,
            fallback=None,
            breaker_name="intent_classifier",
            user_input=user_input,
        )

        if not success or result is None:
            yield {
                "event": "classify_done",
                "request_id": rid,
                "intent": "unknown",
                "confidence": 0.0,
                "route_action": "fallback",
                "degraded": True,
            }
            yield {
                "event": "router_done",
                "request_id": rid,
                "result": {
                    "type": "fallback",
                    "success": True,
                    "message": "系统正在忙，请稍后再试。",
                },
                "degraded": True,
            }
            return

        intent_data = {
            "event": "classify_done",
            "request_id": rid,
            "intent": result.intent.value,
            "confidence": result.confidence,
            "clarification_question": result.clarification_question,
            "entities": result.entities,
        }
        yield intent_data

        # 3. 路由决策
        route = _decide_route(result.confidence, result.intent.value)
        yield {
            "event": "route_decision",
            "request_id": rid,
            "route_action": route,
            "intent": result.intent.value,
            "confidence": result.confidence,
        }

        # 4. 执行
        if route == "execute":
            intent_val = result.intent.value
            if intent_val == IntentType.CRAWL_VIDEO.value:
                yield {"event": "execute_start", "request_id": rid, "action": "crawl"}
                final = _execute_crawl({"entities": result.entities, "user_input": user_input, "request_id": rid})
            elif intent_val == IntentType.QUERY_KNOWLEDGE.value:
                yield {"event": "execute_start", "request_id": rid, "action": "rag"}
                final = _execute_rag({"entities": result.entities, "user_input": user_input, "request_id": rid})
            elif intent_val == IntentType.GENERATE_REPORT.value:
                yield {"event": "execute_start", "request_id": rid, "action": "report"}
                final = _execute_report({"entities": result.entities, "user_input": user_input, "request_id": rid})
            else:
                final = _fallback_node({})
            yield {"event": "execute_done", "request_id": rid, "result": final.get("result", {})}

        elif route == "clarify":
            final = {"result": {
                "type": "clarification",
                "success": True,
                "question": result.clarification_question,
                "original_input": user_input,
            }}

        else:
            final = _fallback_node({"user_input": user_input})

        # 5. 最终结果
        yield {
            "event": "router_done",
            "request_id": rid,
            "result": final.get("result", {}),
            "degraded": final.get("degraded", False),
        }