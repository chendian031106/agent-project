"""
LLM 模型实例工厂

基于 LangChain ChatOpenAI 兼容模式封装通义千问（DashScope）。
自动从 config.py 读取 api_key、base_url、model_name。
自动开启 LangSmith 追踪，确保所有调用都能被监控。

提供两个预置实例：
  - llm: 普通对话模型（qwen-plus）
  - llm_long: 长上下文模型（qwen-long）
"""

import os

from langchain_openai import ChatOpenAI

from utils.config import settings

# ====================================================================
# LangSmith 自动追踪：通过环境变量全局开启
# ====================================================================
os.environ.setdefault("LANGCHAIN_TRACING_V2", "true" if settings.LANGCHAIN_TRACING_V2 else "false")
os.environ.setdefault("LANGCHAIN_ENDPOINT", settings.LANGCHAIN_ENDPOINT)
os.environ.setdefault("LANGCHAIN_PROJECT", settings.LANGCHAIN_PROJECT)
if settings.LANGCHAIN_API_KEY:
    os.environ.setdefault("LANGCHAIN_API_KEY", settings.LANGCHAIN_API_KEY)


def _build_qwen(model_name: str, temperature: float = 0) -> ChatOpenAI:
    """构建通义千问 ChatOpenAI 兼容实例"""
    return ChatOpenAI(
        model=model_name,
        api_key=settings.DASHSCOPE_API_KEY or settings.QWEN_API_KEY,
        base_url=settings.QWEN_BASE_URL,
        temperature=temperature,
    )


# ---- 两个预置实例 ----

# 1. 普通对话模型
llm: ChatOpenAI = _build_qwen(settings.QWEN_MODEL)

# 2. 长上下文模型（文档分析、长视频总结等）
llm_long: ChatOpenAI = _build_qwen(settings.QWEN_LONG_MODEL)


__all__ = ["llm", "llm_long"]