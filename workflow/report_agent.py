"""
ReportAgent — 研报生成智能体

基于 LangGraph StateGraph 构建，将视频处理工作流封装为统一的研报生成接口。

能力：
1. 条件边：crawler 未爬到数据时直接返回"无相关研报"
2. 流式事件回调：每进入/离开一个节点就推送状态，供 SSE 使用
3. run() / stream_run() 两个对外入口
"""

import json
import time
import uuid
from enum import Enum
from typing import Any, AsyncGenerator, Callable, Dict, List, Optional, Union

from langgraph.graph import END, START, StateGraph

from tools.douyin_crawler import crawl_videos
from utils.logger import logger
from workflow.video_processing import VideoProcessingState


# ====================================================================
# 事件模型
# ====================================================================

class EventType(str, Enum):
    NODE_START = "node_start"        # 节点开始
    NODE_END = "node_end"            # 节点结束
    NODE_ERROR = "node_error"        # 节点出错
    WORKFLOW_START = "workflow_start"  # 工作流开始
    WORKFLOW_END = "workflow_end"      # 工作流结束
    WORKFLOW_EARLY_EXIT = "workflow_early_exit"  # 提前结束（无数据）
    REPORT_COMPLETE = "report_complete"  # 报告生成完成


class WorkflowEvent:
    """工作流事件，用于流式推送"""

    def __init__(
        self,
        event_type: EventType,
        node_name: str = "",
        data: Any = None,
        message: str = "",
        request_id: str = "",
    ):
        self.event_type = event_type
        self.node_name = node_name
        self.data = data
        self.message = message
        self.request_id = request_id
        self.timestamp = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event": self.event_type.value,
            "node": self.node_name,
            "data": self.data,
            "message": self.message,
            "request_id": self.request_id,
            "timestamp": self.timestamp,
        }

    def to_sse(self) -> str:
        """序列化为 SSE 数据行"""
        return f"data: {json.dumps(self.to_dict(), ensure_ascii=False)}\n\n"


# ====================================================================
# 节点包装器（注入事件回调）
# ====================================================================

NodeCallback = Callable[[WorkflowEvent], None]


def _wrap_node(node_func, node_name: str, callback: NodeCallback):
    """包装节点函数，注入进入/离开事件回调"""
    def wrapped(state: VideoProcessingState) -> dict:
        callback(WorkflowEvent(
            event_type=EventType.NODE_START,
            node_name=node_name,
            data={"state_keys": list(state.keys())},
            message=f"进入节点: {node_name}",
        ))
        try:
            result = node_func(state)
            callback(WorkflowEvent(
                event_type=EventType.NODE_END,
                node_name=node_name,
                data=result,
                message=f"节点完成: {node_name}",
            ))
            return result
        except Exception as e:
            callback(WorkflowEvent(
                event_type=EventType.NODE_ERROR,
                node_name=node_name,
                data={"error": str(e)},
                message=f"节点失败: {node_name} - {e}",
            ))
            raise
    return wrapped


# ====================================================================
# ReportAgent
# ====================================================================

class ReportAgent:
    """研报生成智能体

    封装视频处理工作流，提供同步和流式两种调用方式。

    用法:
        agent = ReportAgent()
        result = agent.run(douyin_id="kon898")
        # 或
        async for event in agent.stream_run(douyin_id="kon898"):
            print(event.to_sse())
    """

    def __init__(self):
        self._callbacks: List[NodeCallback] = []
        self.graph = self._build_graph()

    # ---- 回调注册 ----

    def on_event(self, callback: NodeCallback):
        """注册事件回调"""
        self._callbacks.append(callback)

    def _emit(self, event: WorkflowEvent):
        """向所有注册的回调推送事件"""
        for cb in self._callbacks:
            try:
                cb(event)
            except Exception as e:
                logger.warning(f"[ReportAgent] 回调异常: {e}")

    # ---- 构建图 ----

    def _build_graph(self):
        """构建 StateGraph，复用 video_processing.py 中的节点函数"""
        from workflow.video_processing import (
            _download_video,
            _extract_audio,
            _extract_ocr,
            _analyze_content,
            _generate_report,
            _process_pdf,
            _ingest_knowledge,
        )

        workflow = StateGraph(VideoProcessingState)

        # 注册节点（包裹回调）
        workflow.add_node("crawler", _wrap_node(_download_video, "crawler", self._emit))
        workflow.add_node("extract_audio", _wrap_node(_extract_audio, "extract_audio", self._emit))
        workflow.add_node("extract_ocr", _wrap_node(_extract_ocr, "extract_ocr", self._emit))
        workflow.add_node("analyze", _wrap_node(_analyze_content, "analyze", self._emit))
        workflow.add_node("generate", _wrap_node(_generate_report, "generate", self._emit))
        workflow.add_node("process_pdf", _wrap_node(_process_pdf, "process_pdf", self._emit))
        workflow.add_node("ingest", _wrap_node(_ingest_knowledge, "ingest", self._emit))

        # START → crawler
        workflow.add_edge(START, "crawler")

        # 条件边：crawler → 有数据 → extract_audio，无数据 → END
        workflow.add_conditional_edges(
            "crawler",
            self._route_after_crawler,
            {"extract_audio": "extract_audio", "no_data": END, "end": END},
        )

        # extract_audio → extract_ocr
        workflow.add_edge("extract_audio", "extract_ocr")

        # 条件边：extract_ocr → analyze / END
        workflow.add_conditional_edges(
            "extract_ocr",
            self._route_after_extract,
            {"analyze": "analyze", "end": END},
        )

        # 条件边：analyze → generate / END
        workflow.add_conditional_edges(
            "analyze",
            self._route_after_analyze,
            {"generate": "generate", "end": END},
        )

        # 条件边：generate → process_pdf / END
        workflow.add_conditional_edges(
            "generate",
            self._route_after_generate,
            {"process_pdf": "process_pdf", "end": END},
        )

        # 条件边：process_pdf → ingest / END
        workflow.add_conditional_edges(
            "process_pdf",
            self._route_after_process_pdf,
            {"ingest": "ingest", "end": END},
        )

        # ingest → END
        workflow.add_edge("ingest", END)

        return workflow.compile()

    # ---- 条件路由 ----

    @staticmethod
    def _route_after_crawler(state: VideoProcessingState) -> str:
        """爬虫后路由：
        - 有数据 → extract_audio
        - 无数据 → no_data（提前结束并返回提示）
        - 出错 → end
        """
        if state.get("download_error"):
            logger.warning(f"[ReportAgent] 爬虫失败: {state['download_error']}")
            return "no_data" if "未获取到视频数据" in (state.get("download_error") or "") else "end"
        if state.get("video_info") and state.get("video_path"):
            return "extract_audio"
        logger.warning("[ReportAgent] 爬虫未返回数据")
        return "no_data"

    @staticmethod
    def _route_after_extract(state: VideoProcessingState) -> str:
        if state.get("extract_error"):
            if state.get("audio_text") or state.get("ocr_text"):
                return "analyze"
            return "end"
        return "analyze"

    @staticmethod
    def _route_after_analyze(state: VideoProcessingState) -> str:
        if state.get("analysis_error") and not state.get("analysis_result"):
            return "end"
        return "generate"

    @staticmethod
    def _route_after_generate(state: VideoProcessingState) -> str:
        if state.get("report_error"):
            return "end"
        return "process_pdf"

    @staticmethod
    def _route_after_process_pdf(state: VideoProcessingState) -> str:
        if state.get("pdf_process_error") and not state.get("pdf_chunks"):
            if state.get("analysis_result"):
                return "ingest"
            return "end"
        return "ingest"

    # ---- 构建初始状态 ----

    @staticmethod
    def _build_initial_state(
        url: str = "",
        douyin_id: str = "",
        request_id: str = "",
    ) -> VideoProcessingState:
        return {
            "url": url,
            "douyin_id": douyin_id,
            "video_info": None,
            "video_path": None,
            "download_error": None,
            "audio_text": None,
            "ocr_text": None,
            "subtitle_text": None,
            "extract_error": None,
            "analysis_result": None,
            "analysis_error": None,
            "report_path": None,
            "report_error": None,
            "pdf_chunks": None,
            "pdf_process_error": None,
            "knowledge_ingested": False,
            "ingest_error": None,
        }

    # ---- 公开接口：同步运行 ----

    def run(
        self,
        url: str = "",
        douyin_id: str = "",
        request_id: str = "",
    ) -> Dict[str, Any]:
        """同步运行研报生成

        Args:
            url: 抖音视频/主页 URL
            douyin_id: 抖音号
            request_id: 请求ID（透传给 LangSmith）

        Returns:
            包含完整结果或错误信息的字典
        """
        rid = request_id or f"report-{uuid.uuid4().hex[:12]}"
        events: List[WorkflowEvent] = []
        self._callbacks.append(events.append)

        self._emit(WorkflowEvent(
            event_type=EventType.WORKFLOW_START,
            message="研报生成工作流启动",
            request_id=rid,
        ))

        initial = self._build_initial_state(url=url, douyin_id=douyin_id, request_id=rid)

        try:
            result = self.graph.invoke(initial)
            final_state = dict(result)

            # 检查是否提前结束（无数据）
            if final_state.get("download_error") and "未获取到视频数据" in (final_state.get("download_error") or ""):
                self._emit(WorkflowEvent(
                    event_type=EventType.WORKFLOW_EARLY_EXIT,
                    message="未爬到任何数据，提前结束",
                    request_id=rid,
                    data={"reason": "no_data", "error": final_state["download_error"]},
                ))
                return {
                    "success": True,
                    "request_id": rid,
                    "has_data": False,
                    "message": "无相关研报",
                    "report_path": None,
                    "summary": "",
                    "details": final_state,
                }

            report_path = final_state.get("report_path") or ""
            analysis = final_state.get("analysis_result") or {}
            summary = analysis.get("summary", "") if isinstance(analysis, dict) else ""

            self._emit(WorkflowEvent(
                event_type=EventType.REPORT_COMPLETE,
                message="研报生成完成",
                request_id=rid,
                data={
                    "report_path": report_path,
                    "summary": summary,
                    "knowledge_ingested": final_state.get("knowledge_ingested", False),
                },
            ))

            self._emit(WorkflowEvent(
                event_type=EventType.WORKFLOW_END,
                message="研报生成工作流结束",
                request_id=rid,
            ))

            return {
                "success": True,
                "request_id": rid,
                "has_data": True,
                "message": "研报生成完成",
                "report_path": report_path,
                "summary": summary,
                "knowledge_ingested": final_state.get("knowledge_ingested", False),
                "details": final_state,
            }

        except Exception as e:
            logger.error(f"[ReportAgent] 运行失败: {e}")
            self._emit(WorkflowEvent(
                event_type=EventType.WORKFLOW_END,
                message=f"工作流异常: {e}",
                request_id=rid,
                data={"error": str(e)},
            ))
            return {
                "success": False,
                "request_id": rid,
                "has_data": False,
                "message": f"研报生成失败: {e}",
                "report_path": None,
                "summary": "",
                "details": {},
            }

    # ---- 公开接口：流式运行 ----

    async def stream_run(
        self,
        url: str = "",
        douyin_id: str = "",
        request_id: str = "",
    ) -> AsyncGenerator[WorkflowEvent, None]:
        """流式运行研报生成

        以异步生成器方式逐个推送 WorkflowEvent，包含每个节点的进入/离开状态。
        适用于 SSE 实时推送场景。

        Yields:
            WorkflowEvent — 每个事件包含 event_type、node_name、data 等
        """
        rid = request_id or f"report-{uuid.uuid4().hex[:12]}"
        event_queue: List[WorkflowEvent] = []
        queue_idx = 0

        def collector(event: WorkflowEvent):
            event.request_id = rid
            event_queue.append(event)

        self._callbacks.append(collector)

        # 推送工作流开始
        yield WorkflowEvent(
            event_type=EventType.WORKFLOW_START,
            message="研报生成工作流启动",
            request_id=rid,
        )

        initial = self._build_initial_state(url=url, douyin_id=douyin_id, request_id=rid)

        try:
            # 使用 graph.astream() 遍历节点
            async for event_data in self.graph.astream(initial):
                # 推送队列中累积的事件
                while queue_idx < len(event_queue):
                    yield event_queue[queue_idx]
                    queue_idx += 1

            # 消费剩余事件
            while queue_idx < len(event_queue):
                yield event_queue[queue_idx]
                queue_idx += 1

            # 获取最终状态
            final_state = dict(self.graph.invoke(initial))

            # 检查提前结束
            if final_state.get("download_error") and "未获取到视频数据" in (final_state.get("download_error") or ""):
                yield WorkflowEvent(
                    event_type=EventType.WORKFLOW_EARLY_EXIT,
                    message="未爬到任何数据，无相关研报",
                    request_id=rid,
                    data={"reason": "no_data"},
                )
                return

            # 推送最终结果
            report_path = final_state.get("report_path") or ""
            analysis = final_state.get("analysis_result") or {}
            summary = analysis.get("summary", "") if isinstance(analysis, dict) else ""

            yield WorkflowEvent(
                event_type=EventType.REPORT_COMPLETE,
                message="研报生成完成",
                request_id=rid,
                data={
                    "report_path": report_path,
                    "summary": summary,
                    "has_data": True,
                    "knowledge_ingested": final_state.get("knowledge_ingested", False),
                    "final_state": final_state,
                },
            )

        except Exception as e:
            logger.error(f"[ReportAgent] 流式运行失败: {e}")
            yield WorkflowEvent(
                event_type=EventType.WORKFLOW_END,
                message=f"工作流异常: {e}",
                request_id=rid,
                data={"error": str(e)},
            )
            return

        yield WorkflowEvent(
            event_type=EventType.WORKFLOW_END,
            message="研报生成工作流结束",
            request_id=rid,
        )