"""
内容处理智能体 — 合并提取与分析

负责从爬取的音频/视频中提取内容，然后对提取的文本进行深度分析和结构化总结。
继承 BaseAgent，使用 LangChain 工具调用模式。

职责：
1. 语音转文字（SpeechToText）
2. 文本深度分析：摘要、关键词、实体、情感、分类
"""

from typing import Any, Dict, List, Optional

from tools.analyzer import (
    analyze_sentiment,
    categorize_content,
    deep_analyze,
    extract_entities,
    extract_keywords,
    summarize_content,
)
from tools.speech_to_text import speech_to_text
from utils.logger import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, create_agent_input

# ============ 系统提示词 ============

CONTENT_PROCESSOR_SYSTEM_PROMPT = """你是一位资深的内容处理专家，擅长从多媒体内容中提取信息并进行分析。

你的能力和约束：
1. 从音频文件中提取语音文字内容（语音转文字）
2. 对提取的文本进行深度分析，包括：
   - 生成简洁但信息完整的摘要
   - 提取关键主题词
   - 识别命名实体（人物、地点、组织等）
   - 分析情感倾向（客观中立）
   - 内容分类（多级分类标签）
3. 生成有洞察力的结构化分析报告，而非简单的信息堆砌

工作时请遵循：
- 先用语音转文字工具提取音频内容
- 再使用分析工具对文本进行深度分析
- 确保分析结果结构化、有条理
- 情感分析要客观中立
- 总结要简明扼要但信息完整
"""


# ============ ContentProcessorAgent ============


class ContentProcessorAgent(BaseAgent):
    """内容处理智能体

    将提取（语音转文字）与分析（摘要/关键词/实体/情感/分类）合并为单一智能体。
    """

    agent_name = "content_processor"
    system_prompt = CONTENT_PROCESSOR_SYSTEM_PROMPT

    def __init__(self, **kwargs: Any) -> None:
        # 合并提取工具和分析工具
        tools = [
            speech_to_text,
            summarize_content,
            extract_keywords,
            extract_entities,
            analyze_sentiment,
            categorize_content,
            deep_analyze,
        ]
        super().__init__(tools=tools, **kwargs)

        logger.info(
            f"[{self.agent_name}] 初始化完成 | "
            f"tools={[t.name for t in self.tools]}"
        )

    # ---------- 便捷方法 ----------

    def extract_audio(self, audio_path: str) -> str:
        """从音频文件提取文字

        Args:
            audio_path: 音频文件路径

        Returns:
            转写后的文本
        """
        logger.info(f"[{self.agent_name}] 语音转文字: {audio_path}")
        try:
            result = speech_to_text.run({"audio_path": audio_path})
            if isinstance(result, str):
                return result
            return str(result)
        except Exception as e:
            logger.error(f"[{self.agent_name}] 语音转文字失败: {e}")
            return ""

    def analyze_content(self, content: str) -> Dict[str, Any]:
        """对文本进行完整分析：摘要、关键词、实体、情感、分类

        Args:
            content: 待分析的文本

        Returns:
            {
                "summary": str,
                "keywords": list[str],
                "entities": list[dict],
                "sentiment": float,
                "sentiment_label": str,
                "categories": list[str],
                "error": str | None
            }
        """
        if not content or not content.strip():
            logger.warning(f"[{self.agent_name}] 无文本内容可分析")
            return {
                "summary": "",
                "keywords": [],
                "entities": [],
                "sentiment": 0.0,
                "sentiment_label": "中性",
                "categories": [],
                "error": "无文本内容",
            }

        logger.info(
            f"[{self.agent_name}] 开始内容分析（文本长度: {len(content)} 字符）"
        )

        result: Dict[str, Any] = {
            "summary": "",
            "keywords": [],
            "entities": [],
            "sentiment": 0.0,
            "sentiment_label": "中性",
            "categories": [],
            "error": None,
        }

        try:
            # 1. 摘要
            raw = summarize_content.invoke({"content": content, "max_length": 300})
            result["summary"] = self._safe_parse(raw, "summary", "")

            # 2. 关键词
            raw = extract_keywords.invoke({"content": content, "count": 10})
            result["keywords"] = self._safe_parse(raw, "keywords", [])

            # 3. 实体
            raw = extract_entities.invoke({"content": content})
            result["entities"] = self._safe_parse(raw, "entities", [])

            # 4. 情感
            raw = analyze_sentiment.invoke({"content": content})
            try:
                import json
                data = json.loads(raw) if isinstance(raw, str) else (raw or {})
                result["sentiment"] = float(data.get("sentiment", 0.0))
                result["sentiment_label"] = data.get("label", "中性")
            except Exception:
                result["sentiment"] = 0.0
                result["sentiment_label"] = "中性"

            # 5. 分类
            raw = categorize_content.invoke({"content": content, "count": 5})
            result["categories"] = self._safe_parse(raw, "categories", [])

        except Exception as e:
            logger.error(f"[{self.agent_name}] 内容分析异常: {e}")
            result["error"] = str(e)

        return result

    # ---------- 向后兼容方法 ----------

    def summarize(self, content: str, max_length: int = 300) -> str:
        """生成摘要（向后兼容）"""
        try:
            raw = summarize_content.invoke({"content": content, "max_length": max_length})
            return self._safe_parse(raw, "summary", "")
        except Exception as e:
            logger.error(f"[{self.agent_name}] 摘要生成失败: {e}")
            return ""

    def execute(self, task: str, **kwargs: Any) -> AgentOutput:
        """执行任务的便捷入口"""
        input_data = create_agent_input(task=task, **kwargs)
        return self.run(input_data)

    # ---------- 内部工具 ----------

    @staticmethod
    def _safe_parse(raw: Any, field: str, fallback: Any = None) -> Any:
        """安全解析工具返回的 JSON 字符串"""
        try:
            import json
            data = json.loads(raw) if isinstance(raw, str) else (raw or {})
            if isinstance(data, dict):
                return data.get(field, fallback)
            return fallback
        except (json.JSONDecodeError, TypeError, AttributeError):
            return fallback


# ============ 模块级便捷引用 ============

content_processor_agent = ContentProcessorAgent()