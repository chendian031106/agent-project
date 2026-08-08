"""
个人文档知识库 API

支持上传本地文档（PDF 等），自动完成分块、向量化、入库。
提供统一的文档管理接口。
"""

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from tools.document_parser import DocumentParserFactory
from tools.rag_engine import RAGEngine
from utils.logger import logger

# ============ 常量 ============

UPLOAD_DIR = Path("./data/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# 最大上传文件大小：50MB
MAX_FILE_SIZE = 50 * 1024 * 1024

# 允许的文件扩展名
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt"}

# ============ 路由 ============

router = APIRouter(prefix="/api/v1/documents", tags=["个人文档知识库"])


# ============ Pydantic 模型 ============


class DocumentInfo(BaseModel):
    """文档信息"""

    doc_id: str = Field(description="文档唯一ID")
    filename: str = Field(description="原始文件名")
    file_type: str = Field(description="文件类型（扩展名）")
    file_size: int = Field(description="文件大小（字节）")
    chunk_count: int = Field(description="分块数量")
    char_count: int = Field(description="总字符数")
    uploaded_at: str = Field(description="上传时间")
    status: str = Field(description="状态: processing / completed / failed")
    error: Optional[str] = Field(default=None, description="错误信息")


class UploadResponse(BaseModel):
    """上传响应"""

    success: bool
    message: str
    document: Optional[DocumentInfo] = None
    inserted: int = 0


class DocumentListResponse(BaseModel):
    """文档列表响应"""

    success: bool
    documents: List[DocumentInfo]
    total: int


# ============ 数据库记录（暂存于 JSON 文件，后续可迁移到数据库）============

_DOCUMENTS_FILE = Path("./data/document_records.json")


def _load_records() -> List[Dict[str, Any]]:
    if _DOCUMENTS_FILE.exists():
        try:
            return json.loads(_DOCUMENTS_FILE.read_text("utf-8"))
        except Exception:
            return []
    return []


def _save_records(records: List[Dict[str, Any]]) -> None:
    _DOCUMENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _DOCUMENTS_FILE.write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# ============ API 端点 ============


@router.post("/upload", response_model=UploadResponse)
async def upload_document(file: UploadFile = File(...)):
    """上传文档并自动入库（分块 → 向量化 → 存入知识库）

    支持格式: PDF（当前就绪）、Word/Excel/PPT（需安装对应依赖库）
    """
    # ---------- 文件校验 ----------
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        supported = ", ".join(sorted(ALLOWED_EXTENSIONS))
        return UploadResponse(
            success=False,
            message=f"不支持的文件格式「{ext}」，当前支持的格式: {supported}",
            inserted=0,
        )

    # ---------- 保存文件 ----------
    doc_id = f"doc-{uuid.uuid4().hex[:12]}"
    safe_filename = f"{doc_id}{ext}"
    filepath = UPLOAD_DIR / safe_filename

    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        return UploadResponse(
            success=False,
            message=f"文件过大（{len(content) / 1024 / 1024:.1f}MB），最大支持 50MB",
            inserted=0,
        )

    filepath.write_bytes(content)
    file_size = len(content)

    logger.info(
        f"[Documents] 文件已保存 | doc_id={doc_id} | filename={file.filename} | "
        f"size={file_size} bytes"
    )

    # 创建记录
    record = {
        "doc_id": doc_id,
        "filename": file.filename,
        "file_type": ext,
        "file_size": file_size,
        "chunk_count": 0,
        "char_count": 0,
        "uploaded_at": datetime.now().isoformat(),
        "status": "processing",
        "error": None,
        "file_path": str(filepath),
    }
    records = _load_records()
    records.append(record)
    _save_records(records)

    # ---------- 解析 + 分块 + 入库 ----------
    try:
        # 检查文件格式是否受支持
        if not DocumentParserFactory.is_supported(str(filepath)):
            record["status"] = "failed"
            record["error"] = f"解析器不支持该格式: {ext}"
            _save_records(records)
            return UploadResponse(
                success=False,
                message=f"解析器不支持该格式: {ext}",
                document=DocumentInfo(**record),
                inserted=0,
            )

        # 1. 解析文档提取文本
        text = DocumentParserFactory.get_parser(str(filepath)).extract_text(str(filepath))
        if not text or not text.strip():
            record["status"] = "failed"
            record["error"] = "文档中未提取到有效文本内容"
            _save_records(records)
            return UploadResponse(
                success=False,
                message="文档中未提取到有效文本内容",
                document=DocumentInfo(**record),
                inserted=0,
            )

        char_count = len(text)

        # 2. 分块
        parser = DocumentParserFactory.get_parser(str(filepath))
        chunks = parser.chunk_text(text, chunk_size=500, overlap=50)

        if not chunks:
            record["status"] = "failed"
            record["error"] = "文本分块后为空"
            _save_records(records)
            return UploadResponse(
                success=False,
                message="文本分块后为空",
                document=DocumentInfo(**record),
                inserted=0,
            )

        # 3. 向量化 + 入库
        rag = RAGEngine()
        inserted = rag.add_documents_impl(
            contents=chunks,
            video_id=doc_id,
            title=file.filename,
            author="个人文档",
            tags=[f"文件类型:{ext}", "个人文档"],
            source_url="",
            metadata={
                "source": "document_upload",
                "doc_id": doc_id,
                "filename": file.filename,
                "file_type": ext,
                "file_size": file_size,
            },
        )

        # 更新记录
        record["chunk_count"] = len(chunks)
        record["char_count"] = char_count
        record["status"] = "completed"
        _save_records(records)

        logger.info(
            f"[Documents] 入库完成 | doc_id={doc_id} | "
            f"chunks={len(chunks)} | inserted={inserted} | chars={char_count}"
        )

        return UploadResponse(
            success=True,
            message=f"文档「{file.filename}」入库成功，共 {inserted} 条记录",
            document=DocumentInfo(**record),
            inserted=inserted,
        )

    except ImportError as e:
        record["status"] = "failed"
        record["error"] = str(e)
        _save_records(records)
        return UploadResponse(
            success=False,
            message=str(e),
            document=DocumentInfo(**record),
            inserted=0,
        )

    except Exception as e:
        record["status"] = "failed"
        record["error"] = f"{type(e).__name__}: {e}"
        _save_records(records)
        logger.error(f"[Documents] 处理失败 | doc_id={doc_id} | error={e}")
        return UploadResponse(
            success=False,
            message=f"文档处理失败: {e}",
            document=DocumentInfo(**record),
            inserted=0,
        )


@router.get("/list", response_model=DocumentListResponse)
async def list_documents():
    """获取已上传的文档列表"""
    records = _load_records()
    # 按上传时间降序排列
    records.sort(key=lambda r: r.get("uploaded_at", ""), reverse=True)
    documents = [DocumentInfo(**r) for r in records]
    return DocumentListResponse(
        success=True,
        documents=documents,
        total=len(documents),
    )


@router.delete("/{doc_id}", response_model=UploadResponse)
async def delete_document(doc_id: str):
    """删除文档及其知识库记录"""
    records = _load_records()
    target = None
    for r in records:
        if r["doc_id"] == doc_id:
            target = r
            break

    if not target:
        return UploadResponse(
            success=False,
            message=f"文档不存在: {doc_id}",
            inserted=0,
        )

    # 删除知识库记录
    try:
        rag = RAGEngine()
        deleted = rag.delete_impl(video_id=doc_id)
        logger.info(f"[Documents] 删除知识库记录 | doc_id={doc_id} | deleted={deleted}")
    except Exception as e:
        logger.warning(f"[Documents] 删除知识库记录失败: {e}")
        deleted = 0

    # 删除本地文件
    file_path = target.get("file_path", "")
    if file_path:
        try:
            p = Path(file_path)
            if p.exists():
                p.unlink()
        except Exception as e:
            logger.warning(f"[Documents] 删除本地文件失败: {e}")

    # 删除记录
    records = [r for r in records if r["doc_id"] != doc_id]
    _save_records(records)

    return UploadResponse(
        success=True,
        message=f"文档已删除，移除 {deleted} 条知识库记录",
        inserted=0,
    )


@router.get("/stats", response_model=dict)
async def get_document_stats():
    """获取文档库统计信息"""
    records = _load_records()
    completed = sum(1 for r in records if r["status"] == "completed")
    failed = sum(1 for r in records if r["status"] == "failed")
    processing = sum(1 for r in records if r["status"] == "processing")
    total_chunks = sum(r.get("chunk_count", 0) for r in records)
    total_chars = sum(r.get("char_count", 0) for r in records)

    # 按文件类型统计
    type_stats: Dict[str, int] = {}
    for r in records:
        ft = r.get("file_type", "unknown")
        type_stats[ft] = type_stats.get(ft, 0) + 1

    return {
        "success": True,
        "total_documents": len(records),
        "completed": completed,
        "failed": failed,
        "processing": processing,
        "total_chunks": total_chunks,
        "total_chars": total_chars,
        "by_type": type_stats,
    }