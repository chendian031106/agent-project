"""
MCP 工具注册表

将 tools/ 目录中的业务工具注册为 MCP 兼容的工具定义。
每个工具定义包含 name、description 和 input_schema（JSON Schema）。

新增工具只需在此追加注册列表，无需修改 MCP 服务器核心代码。
"""

from typing import Any, Callable, Dict, List

# ====================================================================
# MCP 工具定义结构
# ====================================================================

class MCPToolDef:
    """单个 MCP 工具的定义"""

    def __init__(
        self,
        name: str,
        description: str,
        handler: Callable,
        input_schema: Dict[str, Any],
    ):
        self.name = name
        self.description = description
        self.handler = handler
        self.input_schema = input_schema

    def to_dict(self) -> Dict[str, Any]:
        """返回 JSON-RPC 2.0 tools/list 兼容格式"""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }

    def execute(self, arguments: Dict[str, Any]) -> Any:
        """执行工具并返回结果"""
        return self.handler(**arguments)


# ====================================================================
# 工具注册表
# ====================================================================

_TOOL_REGISTRY: Dict[str, MCPToolDef] = {}


def register_tool(tool: MCPToolDef) -> None:
    """向注册表添加一个工具"""
    _TOOL_REGISTRY[tool.name] = tool


def list_tools() -> List[Dict[str, Any]]:
    """返回所有已注册的工具定义列表（给 tools/list 用）"""
    return [t.to_dict() for t in _TOOL_REGISTRY.values()]


def call_tool(name: str, arguments: Dict[str, Any]) -> Any:
    """调用指定名称的工具（给 tools/call 用）"""
    tool = _TOOL_REGISTRY.get(name)
    if not tool:
        raise ValueError(f"未知工具: {name}")
    return tool.execute(arguments)


# ====================================================================
# 注册业务工具
# ====================================================================

# ---- 语音转文字 ----
try:
    from tools.speech_to_text import _get_stt

    def _speech_to_text_handler(audio_path: str) -> str:
        return _get_stt().transcribe(audio_path)

    register_tool(MCPToolDef(
        name="speech_to_text",
        description="将音频文件转写为文字（支持 MP3/WAV 等格式）",
        handler=_speech_to_text_handler,
        input_schema={
            "type": "object",
            "properties": {
                "audio_path": {
                    "type": "string",
                    "description": "本地音频文件路径",
                }
            },
            "required": ["audio_path"],
        },
    ))
except ImportError:
    pass

# ---- 知识库搜索 ----
try:
    from tools.rag_engine import search_knowledge

    def _search_handler(query: str, top_k: int = 5, author: str = "") -> list:
        return search_knowledge(query, top_k, author)

    register_tool(MCPToolDef(
        name="rag_search",
        description="从知识库中语义搜索相关内容",
        handler=_search_handler,
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索查询文本"},
                "top_k": {"type": "integer", "description": "返回结果数量", "default": 5},
                "author": {"type": "string", "description": "按博主过滤（可选）", "default": ""},
            },
            "required": ["query"],
        },
    ))
except ImportError:
    pass

# ---- 知识库添加文档 ----
try:
    from tools.rag_engine import add_documents

    def _add_handler(contents: list, video_id: str = "", title: str = "", author: str = "") -> int:
        return add_documents(contents, video_id, title, author)

    register_tool(MCPToolDef(
        name="rag_add",
        description="向知识库添加文档（自动分块并向量化）",
        handler=_add_handler,
        input_schema={
            "type": "object",
            "properties": {
                "contents": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "文本内容列表",
                },
                "video_id": {"type": "string", "description": "关联视频ID（可选）", "default": ""},
                "title": {"type": "string", "description": "文档标题（可选）", "default": ""},
                "author": {"type": "string", "description": "博主昵称（可选）", "default": ""},
            },
            "required": ["contents"],
        },
    ))
except ImportError:
    pass

# ---- 抓取抖音视频 ----
try:
    import json
    from tools.douyin_crawler import (
        get_video_info,
        download_video_audio,
    )

    def _crawl_video_handler(url: str) -> dict:
        # get_video_info 和 download_video_audio 是 @tool 函数，返回 JSON 字符串
        info_raw = get_video_info(url)
        audio_raw = download_video_audio(url)
        info = json.loads(info_raw) if isinstance(info_raw, str) else info_raw
        audio = json.loads(audio_raw) if isinstance(audio_raw, str) else audio_raw
        return {
            "video_info": info,
            "audio": audio,
        }

    register_tool(MCPToolDef(
        name="crawl_douyin_video",
        description="获取抖音视频元数据并下载音频（供语音识别使用）",
        handler=_crawl_video_handler,
        input_schema={
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "抖音视频分享链接"},
            },
            "required": ["url"],
        },
    ))
except ImportError:
    pass

# ---- PDF 生成 ----
try:
    from tools.pdf_generator import generate_pdf_report

    def _pdf_handler(content: str, title: str = "报告") -> str:
        return generate_pdf_report(content, title)

    register_tool(MCPToolDef(
        name="generate_pdf",
        description="根据文本内容生成 PDF 报告",
        handler=_pdf_handler,
        input_schema={
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "报告文本内容（支持 Markdown）"},
                "title": {"type": "string", "description": "报告标题", "default": "报告"},
            },
            "required": ["content"],
        },
    ))
except ImportError:
    pass