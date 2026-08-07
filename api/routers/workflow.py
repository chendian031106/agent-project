"""
视频处理工作流 API 路由

触发完整流水线：下载 → 语音转文字 → 内容分析 → PDF报告 → PDF预处理 → 知识入库
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from workflow.video_processing import VideoProcessingWorkflow
from utils.logger import logger


router = APIRouter(prefix="/workflow", tags=["workflow"])


class WorkflowRequest(BaseModel):
    url: str
    keyword: str = ""


class WorkflowResponse(BaseModel):
    success: bool
    video_id: str
    video_path: str
    knowledge_ingested: bool
    steps: dict


@router.post("/run", response_model=dict)
def run_workflow(request: WorkflowRequest):
    """触发完整视频处理工作流"""
    url = request.url
    logger.info(f"[workflow_api] 开始工作流 | url={url}")

    if not url:
        raise HTTPException(status_code=400, detail="URL 不能为空")

    try:
        workflow = VideoProcessingWorkflow()
        result = workflow.run(url=url, keyword=request.keyword)

        success = not result.get("download_error") and not result.get("analysis_error")

        video_info = result.get("video_info", {}) or {}
        video_id = video_info.get("video_id", "") if isinstance(video_info, dict) else ""

        logger.info(f"[workflow_api] 工作流完成 | success={success} | video_id={video_id}")

        return {
            "success": success,
            "video_id": video_id,
            "title": video_info.get("title", "") if isinstance(video_info, dict) else "",
            "video_path": result.get("video_path", "") or "",
            "knowledge_ingested": result.get("knowledge_ingested", False),
            "steps": {
                "download": not bool(result.get("download_error")),
                "extract": not bool(result.get("extract_error")),
                "analyze": not bool(result.get("analysis_error")),
                "generate_report": not bool(result.get("report_error")),
                "process_pdf": not bool(result.get("pdf_process_error")),
                "ingest": result.get("knowledge_ingested", False),
            },
            "errors": {
                k: v for k, v in result.items()
                if k.endswith("_error") and v
            },
        }

    except Exception as e:
        logger.error(f"[workflow_api] 工作流异常: {type(e).__name__}: {e}")
        raise HTTPException(status_code=500, detail=str(e))