"""
意图分类器 — Few-Shot 结构化 Prompt

通过轻量模型（qwen-turbo）对用户输入进行意图识别，
返回意图类型、置信度及提取的关键实体。

意图类型：
  - crawl_video      : 爬取/获取抖音视频
  - query_knowledge  : 查询知识库/问答
  - generate_report  : 生成研报/分析报告
  - unknown          : 无法识别
"""

import json
import time
from enum import Enum
from typing import Any, Dict, List, Optional

from utils.logger import logger


# ====================================================================
# 意图定义
# ====================================================================

class IntentType(str, Enum):
    CRAWL_VIDEO = "crawl_video"
    QUERY_KNOWLEDGE = "query_knowledge"
    GENERATE_REPORT = "generate_report"
    CLARIFY_NEEDED = "clarify_needed"  # 需要向用户澄清
    UNKNOWN = "unknown"


class IntentResult:
    """意图识别结果"""

    def __init__(
        self,
        intent: IntentType = IntentType.UNKNOWN,
        confidence: float = 0.0,
        clarification_question: str = "",
        entities: Dict[str, Any] = None,
        raw_response: str = "",
        latency_ms: int = 0,
    ):
        self.intent = intent
        self.confidence = confidence
        self.clarification_question = clarification_question
        self.entities = entities or {}
        self.raw_response = raw_response
        self.latency_ms = latency_ms

    def is_high_confidence(self) -> bool:
        return self.confidence > 0.85

    def needs_clarification(self) -> bool:
        return 0.5 <= self.confidence <= 0.85

    def is_low_confidence(self) -> bool:
        return self.confidence < 0.5

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent.value if isinstance(self.intent, IntentType) else self.intent,
            "confidence": round(self.confidence, 4),
            "clarification_question": self.clarification_question,
            "entities": self.entities,
            "latency_ms": self.latency_ms,
        }


# ====================================================================
# Few-Shot Prompt 模板
# ====================================================================

SYSTEM_PROMPT = """你是抖音内容分析系统的意图识别专家。
你的任务是从用户输入中识别出明确的意图，并提取关键实体。

== 可识别的意图 ==

1. crawl_video — 用户想要爬取某个抖音视频的音频
   例: "帮我爬一下这个视频 https://www.douyin.com/video/123456"
   例: "提取这个视频的音频 https://v.douyin.com/xxxxx/"

2. query_knowledge — 用户想基于已有知识库查询/问答
   例: "之前爬过的视频里，有哪些提到了AI技术？"
   例: "搜索关于机器学习的文章"

3. generate_report — 用户想生成分析报告/研报
   例: "帮我生成一份关于 kon898 的研报"
   例: "分析这个视频的主要内容并生成报告"

4. unknown — 无法识别上述任何意图

== 输出格式 ==

你必须严格按照以下 JSON 格式输出（不要包含 markdown 代码块标记）：

{
    "intent": "crawl_video | query_knowledge | generate_report | unknown",
    "confidence": 0.0~1.0,
    "reason": "简短的分析理由",
    "entities": {
        "url": "提取出的抖音视频URL（如果有）",
        "keyword": "提取出的关键词/主题（如果有）"
    },
    "clarification_question": "如果 confidence 在0.5~0.85之间，填写追问问题；否则填空字符串"
}

== Few-Shot 示例 ==

【用户】帮我爬一下这个视频 https://www.douyin.com/video/1234567890
【输出】{"intent": "crawl_video", "confidence": 0.96, "reason": "明确要求爬取抖音视频，提供了视频URL", "entities": {"url": "https://www.douyin.com/video/1234567890", "keyword": ""}, "clarification_question": ""}

【用户】提取这个视频的音频 https://v.douyin.com/abc123/
【输出】{"intent": "crawl_video", "confidence": 0.94, "reason": "要求提取视频音频，提供了抖音短链接", "entities": {"url": "https://v.douyin.com/abc123/", "keyword": ""}, "clarification_question": ""}

【用户】之前有没有关于大模型的视频
【输出】{"intent": "query_knowledge", "confidence": 0.92, "reason": "用户在查询知识库中已有的内容", "entities": {"keyword": "大模型", "url": ""}, "clarification_question": ""}

【用户】帮我分析一下这个视频，内容是人工智能
【输出】{"intent": "generate_report", "confidence": 0.88, "reason": "用户要求分析视频并生成报告", "entities": {"keyword": "人工智能", "url": ""}, "clarification_question": ""}

【用户】视频
【输出】{"intent": "unknown", "confidence": 0.35, "reason": "输入过于简短模糊，无法判断具体意图", "entities": {}, "clarification_question": "你是想爬取抖音视频、查询已有视频内容，还是生成分析报告？请提供视频链接或具体说明。"}

【用户】你好
【输出】{"intent": "unknown", "confidence": 0.10, "reason": "问候语，不包含任何业务意图", "entities": {}, "clarification_question": "请问你需要我做什么？我可以帮你爬取抖音视频、查询知识库内容或生成分析报告。"}

【用户】我想看看
【输出】{"intent": "unknown", "confidence": 0.25, "reason": "表达模糊，无法确定具体任务", "entities": {}, "clarification_question": "你是想爬视频还是查询视频内容？请提供视频链接或关键词。"}
"""


# ====================================================================
# LLM 调用（轻量模型）
# ====================================================================

def _call_llm(prompt: str) -> str:
    """调用轻量 LLM 进行意图分类"""
    from langchain_openai import ChatOpenAI
    from utils.config import settings

    llm = ChatOpenAI(
        model="qwen-turbo",
        api_key=settings.DASHSCOPE_API_KEY or settings.QWEN_API_KEY,
        base_url=settings.QWEN_BASE_URL,
        temperature=0.1,  # 低温度保证一致性
        max_tokens=512,
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    resp = llm.invoke(messages)
    return resp.content or ""


# ====================================================================
# 意图分类主函数
# ====================================================================

def classify_intent(user_input: str) -> IntentResult:
    """对用户输入进行意图分类

    Args:
        user_input: 用户原始输入文本

    Returns:
        IntentResult 对象，包含意图、置信度、实体等
    """
    start = time.time()

    if not user_input or not user_input.strip():
        return IntentResult(
            intent=IntentType.UNKNOWN,
            confidence=0.0,
            clarification_question="请输入有效内容。",
        )

    logger.info(f"[IntentClassifier] 开始分类: '{user_input[:60]}...'")

    try:
        raw = _call_llm(user_input)
        # 清理可能的 markdown 代码块标记
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[1].rsplit("\n", 1)[0].strip()
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3].strip()

        data = json.loads(cleaned)
        intent_str = data.get("intent", "unknown")
        confidence = float(data.get("confidence", 0.0))
        entities = data.get("entities", {})
        clarification = data.get("clarification_question", "")

        # 校验 intent 是否合法
        try:
            intent = IntentType(intent_str)
        except ValueError:
            intent = IntentType.UNKNOWN

        elapsed = int((time.time() - start) * 1000)
        logger.info(
            f"[IntentClassifier] 结果: intent={intent.value} | "
            f"confidence={confidence:.2f} | latency={elapsed}ms"
        )

        return IntentResult(
            intent=intent,
            confidence=min(max(confidence, 0.0), 1.0),
            clarification_question=clarification,
            entities=entities,
            raw_response=raw,
            latency_ms=elapsed,
        )

    except json.JSONDecodeError as e:
        logger.error(f"[IntentClassifier] JSON 解析失败: {e}, raw={raw}")
        elapsed = int((time.time() - start) * 1000)
        return IntentResult(
            intent=IntentType.UNKNOWN,
            confidence=0.3,
            clarification_question="我没理解你的意思，你是想爬取视频还是查询已有内容？",
            latency_ms=elapsed,
        )

    except Exception as e:
        logger.error(f"[IntentClassifier] 分类失败: {type(e).__name__}: {e}")
        elapsed = int((time.time() - start) * 1000)
        return IntentResult(
            intent=IntentType.UNKNOWN,
            confidence=0.0,
            clarification_question="系统繁忙，请稍后再试。",
            latency_ms=elapsed,
        )


# ====================================================================
# 快捷测试
# ====================================================================

if __name__ == "__main__":
    test_cases = [
        "爬取 kon898 的最新视频",
        "之前有没有关于大模型的视频",
        "帮我生成一份报告",
        "视频",
        "你好",
    ]
    for case in test_cases:
        result = classify_intent(case)
        print(f"输入: {case}")
        print(f"  意图: {result.intent.value} | 置信度: {result.confidence:.2f}")
        if result.clarification_question:
            print(f"  追问: {result.clarification_question}")
        print()