from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from api.schemas.request import CrawlRequest
from api.schemas.response import CrawlTaskInfo, ApiResponse
from database.session import get_db
from database.models import CrawlTask, Video
from tools.douyin_crawler import DouyinCrawler
from utils.logger import logger
from datetime import datetime, timedelta

router = APIRouter(prefix="/crawler", tags=["crawler"])

@router.post("/start", response_model=ApiResponse)
def start_crawl(request: CrawlRequest, db: Session = Depends(get_db)):
    crawler = DouyinCrawler()
    results = []
    
    for url in request.urls:
        url_str = str(url)
        
        try:
            result = {}
            if request.crawl_type == "audio":
                # 只爬取音频
                result = crawler._download_audio(url_str)
                result["video_id"] = result.get("video_id", "")
                result["title"] = result.get("title", "")
            elif request.crawl_type == "video":
                # 只爬取视频
                result = crawler._download_single_video(url_str)
                video_info = result.get("video_info")
                result["video_id"] = video_info.video_id if video_info else ""
                result["title"] = video_info.title if video_info else ""
            else:
                # both: 先爬视频，再提取音频
                vid_result = crawler._download_single_video(url_str)
                video_info = vid_result.get("video_info")
                result["video_id"] = video_info.video_id if video_info else ""
                result["title"] = video_info.title if video_info else ""
                result["success"] = vid_result.get("success", False)
                result["error"] = vid_result.get("error")
                result["video_info"] = video_info
                if vid_result.get("success"):
                    audio_result = crawler._download_audio(url_str)
                    result["audio_path"] = audio_result.get("audio_path", "")
                    # 用音频路径作为 video_path（STT 读取音频文件）
                    if audio_result.get("audio_path"):
                        result["video_path"] = audio_result.get("audio_path")
            
            task = CrawlTask(
                url=url_str,
                status="completed" if result.get("success") else "failed",
                last_run_at=datetime.now(),
                next_run_at=datetime.now() + timedelta(seconds=request.monitor_interval) if request.auto_monitor else None
            )
            db.add(task)
            db.commit()
            
            results.append({
                "url": url_str,
                "status": "success" if result.get("success") else "failed",
                "task_id": task.id,
                "video_id": result.get("video_id"),
                "title": result.get("title"),
                "error": result.get("error")
            })
            
            # 成功后创建 Video 数据库记录，供后续分析使用
            if result.get("success") and result.get("video_id"):
                vid = result.get("video_id")
                # 获取视频文件路径
                video_path = ""
                video_info = result.get("video_info")
                if video_info:
                    video_path = getattr(video_info, "file_path", "")
                if not video_path:
                    video_path = result.get("video_path", result.get("audio_path", ""))
                
                existing_video = db.query(Video).filter(Video.id == vid).first()
                if existing_video:
                    # 更新已有记录的路径
                    if not existing_video.video_path and video_path:
                        existing_video.video_path = video_path
                        db.commit()
                        logger.info(f"更新视频路径: {vid} | path={video_path}")
                else:
                    video_record = Video(
                        id=vid,
                        title=result.get("title", "")[:500],
                        url=url_str,
                        video_path=video_path,
                        status="downloaded",
                        crawl_time=datetime.now(),
                    )
                    db.add(video_record)
                    db.commit()
                    logger.info(f"创建视频记录: {vid} | path={video_path}")
            
            logger.info(f"爬取结果: {url_str} -> {'成功' if result.get('success') else '失败'}")
        except Exception as e:
            task = CrawlTask(
                url=url_str,
                status="failed",
                error_message=str(e)
            )
            db.add(task)
            db.commit()
            
            results.append({
                "url": url_str,
                "status": "failed",
                "task_id": task.id,
                "error": str(e)
            })
            logger.error(f"爬取失败 {url_str}: {e}")
    
    return {"success": True, "message": "爬取任务完成", "data": {"results": results}}

@router.get("/tasks", response_model=list[CrawlTaskInfo])
async def get_crawl_tasks(status: str = None, db: Session = Depends(get_db)):
    query = db.query(CrawlTask)
    if status:
        query = query.filter(CrawlTask.status == status)
    return query.order_by(CrawlTask.created_at.desc()).all()

@router.get("/tasks/{task_id}", response_model=CrawlTaskInfo)
async def get_crawl_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(CrawlTask).filter(CrawlTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task

@router.delete("/tasks/{task_id}", response_model=ApiResponse)
async def delete_crawl_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(CrawlTask).filter(CrawlTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    
    db.delete(task)
    db.commit()
    return {"success": True, "message": "任务已删除"}