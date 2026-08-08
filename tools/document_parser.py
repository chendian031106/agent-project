"""
文档解析器 — 支持多格式文本提取

使用工厂模式设计，当前支持 PDF 解析。
可扩展支持 Word(.docx)、Excel(.xlsx/.xls)、PPT(.pptx)。

用法:
    parser = DocumentParserFactory.get_parser("example.pdf")
    text = parser.extract_text("example.pdf")
    chunks = parser.chunk_text(text, chunk_size=500, overlap=50)
"""

import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Optional

from utils.logger import logger


# ============ 抽象基类 ============


class BaseDocumentParser(ABC):
    """文档解析器抽象基类"""

    @abstractmethod
    def extract_text(self, file_path: str) -> str:
        """从文件中提取纯文本"""
        ...

    @abstractmethod
    def supported_extensions(self) -> List[str]:
        """支持的扩展名列表"""
        ...

    def chunk_text(
        self, text: str, chunk_size: int = 500, overlap: int = 50
    ) -> List[str]:
        """将文本按语义边界分块

        优先在句号、换行等自然边界处切分。
        """
        if not text or not text.strip():
            return []

        text = text.strip()
        if len(text) <= chunk_size:
            return [text]

        separators = ["\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "; "]

        chunks: List[str] = []
        self._split_recursive(text, separators, chunk_size, overlap, chunks)

        # 合并过短的尾部
        if len(chunks) >= 2 and len(chunks[-1]) < 50:
            chunks[-2] = chunks[-2] + chunks[-1]
            chunks.pop()

        return chunks

    @staticmethod
    def _split_recursive(
        text: str,
        separators: List[str],
        chunk_size: int,
        overlap: int,
        result: List[str],
    ) -> None:
        """递归分块辅助"""
        if not text:
            return

        if len(text) <= chunk_size:
            result.append(text)
            return

        for sep in separators:
            if sep in text:
                parts = text.split(sep)
                current = ""
                for part in parts:
                    if len(current) + len(sep) + len(part) <= chunk_size:
                        current = (current + sep + part) if current else part
                    else:
                        if current:
                            result.append(current)
                        if overlap > 0 and current:
                            overlap_text = (
                                current[-overlap:]
                                if len(current) > overlap
                                else current
                            )
                            current = overlap_text + sep + part
                        else:
                            current = part
                if current:
                    result.append(current)
                return

        # 无法用分隔符切分，强制按字符数切分
        for i in range(0, len(text), chunk_size - overlap):
            chunk = text[i : i + chunk_size]
            if chunk:
                result.append(chunk)


# ============ PDF 解析器 ============


class PDFParser(BaseDocumentParser):
    """PDF 文档解析器（基于 pypdf）"""

    def supported_extensions(self) -> List[str]:
        return [".pdf"]

    def extract_text(self, file_path: str) -> str:
        """从 PDF 中提取纯文本，逐页提取并用换行分隔"""
        try:
            import pypdf

            reader = pypdf.PdfReader(file_path)
            pages = []
            for page_num, page in enumerate(reader.pages):
                text = page.extract_text()
                if text and text.strip():
                    pages.append(text.strip())

            if not pages:
                logger.warning(f"[PDFParser] PDF 无有效文本: {file_path}")
                return ""

            full_text = "\n\n".join(pages)
            logger.info(
                f"[PDFParser] PDF 提取完成 | 页数={len(reader.pages)} | "
                f"有效页={len(pages)} | 字符数={len(full_text)}"
            )
            return full_text

        except ImportError:
            logger.error("[PDFParser] 请安装 pypdf: pip install pypdf")
            raise
        except Exception as e:
            logger.error(f"[PDFParser] PDF 解析失败: {type(e).__name__}: {e}")
            raise


# ============ Word 解析器（预留）============


class WordParser(BaseDocumentParser):
    """Word 文档解析器（基于 python-docx）

    需要安装: pip install python-docx
    """

    def supported_extensions(self) -> List[str]:
        return [".docx", ".doc"]

    def extract_text(self, file_path: str) -> str:
        try:
            from docx import Document

            doc = Document(file_path)
            paragraphs = [p.text for p in doc.paragraphs if p.text and p.text.strip()]
            if not paragraphs:
                logger.warning(f"[WordParser] Word 文档无有效文本: {file_path}")
                return ""

            full_text = "\n\n".join(paragraphs)
            logger.info(
                f"[WordParser] Word 提取完成 | 段落数={len(paragraphs)} | "
                f"字符数={len(full_text)}"
            )
            return full_text

        except ImportError:
            raise ImportError(
                "请安装 python-docx: pip install python-docx"
            ) from None
        except Exception as e:
            logger.error(f"[WordParser] Word 解析失败: {type(e).__name__}: {e}")
            raise


# ============ Excel 解析器（预留）============


class ExcelParser(BaseDocumentParser):
    """Excel 文档解析器（基于 openpyxl）

    需要安装: pip install openpyxl
    """

    def supported_extensions(self) -> List[str]:
        return [".xlsx", ".xls"]

    def extract_text(self, file_path: str) -> str:
        try:
            import openpyxl

            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            rows = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                sheet_rows = []
                for row in ws.iter_rows(values_only=True):
                    cells = [str(c) for c in row if c is not None]
                    if cells:
                        sheet_rows.append(" | ".join(cells))
                if sheet_rows:
                    rows.append(f"【表格: {sheet_name}】")
                    rows.extend(sheet_rows)

            wb.close()

            if not rows:
                logger.warning(f"[ExcelParser] Excel 无有效数据: {file_path}")
                return ""

            full_text = "\n".join(rows)
            logger.info(
                f"[ExcelParser] Excel 提取完成 | 工作表数={len(wb.sheetnames)} | "
                f"字符数={len(full_text)}"
            )
            return full_text

        except ImportError:
            raise ImportError(
                "请安装 openpyxl: pip install openpyxl"
            ) from None
        except Exception as e:
            logger.error(f"[ExcelParser] Excel 解析失败: {type(e).__name__}: {e}")
            raise


# ============ PPT 解析器（预留）============


class PPTParser(BaseDocumentParser):
    """PPT 文档解析器（基于 python-pptx）

    需要安装: pip install python-pptx
    """

    def supported_extensions(self) -> List[str]:
        return [".pptx", ".ppt"]

    def extract_text(self, file_path: str) -> str:
        try:
            from pptx import Presentation

            prs = Presentation(file_path)
            slides = []
            for slide_num, slide in enumerate(prs.slides, 1):
                slide_texts = []
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text and shape.text.strip():
                        slide_texts.append(shape.text.strip())
                if slide_texts:
                    slides.append(f"【第 {slide_num} 页】\n" + "\n".join(slide_texts))

            if not slides:
                logger.warning(f"[PPTParser] PPT 无有效文本: {file_path}")
                return ""

            full_text = "\n\n".join(slides)
            logger.info(
                f"[PPTParser] PPT 提取完成 | 页数={len(prs.slides)} | "
                f"有效页={len(slides)} | 字符数={len(full_text)}"
            )
            return full_text

        except ImportError:
            raise ImportError(
                "请安装 python-pptx: pip install python-pptx"
            ) from None
        except Exception as e:
            logger.error(f"[PPTParser] PPT 解析失败: {type(e).__name__}: {e}")
            raise


# ============ 工厂类 ============


class DocumentParserFactory:
    """文档解析器工厂

    根据文件扩展名自动选择合适的解析器。
    注册新的解析器只需在 _PARSERS 字典中添加即可。
    """

    _PARSERS: List[BaseDocumentParser] = [
        PDFParser(),
        WordParser(),
        ExcelParser(),
        PPTParser(),
    ]

    @classmethod
    def get_parser(cls, file_path: str) -> BaseDocumentParser:
        """根据文件扩展名获取对应的解析器

        Args:
            file_path: 文件路径

        Returns:
            对应的解析器实例

        Raises:
            ValueError: 不支持的文件格式
        """
        ext = Path(file_path).suffix.lower()
        for parser in cls._PARSERS:
            if ext in parser.supported_extensions():
                logger.debug(f"[DocumentParserFactory] 选择解析器: {type(parser).__name__} | 扩展名: {ext}")
                return parser

        supported = ", ".join(
            ext for p in cls._PARSERS for ext in p.supported_extensions()
        )
        raise ValueError(
            f"不支持的文件格式「{ext}」，当前支持的格式: {supported}"
        )

    @classmethod
    def is_supported(cls, file_path: str) -> bool:
        """检查文件格式是否受支持"""
        ext = Path(file_path).suffix.lower()
        for parser in cls._PARSERS:
            if ext in parser.supported_extensions():
                return True
        return False

    @classmethod
    def supported_formats(cls) -> List[str]:
        """获取所有支持的格式列表"""
        formats = []
        for parser in cls._PARSERS:
            formats.extend(parser.supported_extensions())
        return sorted(formats)

    @classmethod
    def parse_and_chunk(
        cls,
        file_path: str,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
    ) -> List[str]:
        """一站式解析 + 分块

        Args:
            file_path: 文件路径
            chunk_size: 每块最大字符数
            chunk_overlap: 块间重叠字符数

        Returns:
            分块后的文本列表
        """
        parser = cls.get_parser(file_path)
        text = parser.extract_text(file_path)
        return parser.chunk_text(text, chunk_size, chunk_overlap)