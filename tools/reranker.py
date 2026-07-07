"""
重排序器 — Cross-Encoder 风格 LLM 重排序

从混合检索结果中取出 top_k * 3 个候选，
使用轻量 LLM（qwen-turbo）逐对打分重排，将最相关结果提升到顶部。

为什么需要重排序：
  - 向量检索只捕捉"语义相似"，可能漏掉精准匹配
  - 关键词检索只捕捉"文字匹配"，可能漏掉同义表达
  - 重排序融合两者，用 LLM 判断"到底哪个结果真正回答了用户问题"
"""

import json
import time
from typing import Any, Dict, List, Optional

from utils.logger import logger


def rerank(
    query: str,
    candidates: List[Dict[str, Any]],
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """对搜索结果进行 LLM 重排序

    将候选列表逐条交给 LLM 评估相关性，按综合得分重新排序。

    Args:
        query: 原始查询
        candidates: 候选结果列表，每项至少含 content、title、combined_score
        top_k: 最终返回条数

    Returns:
        重排序后的结果列表，每项新增 rerank_score 字段
    """
    if not candidates:
        return []

    # 少于 3 条无需重排序
    if len(candidates) <= 2:
        for c in candidates:
            c["rerank_score"] = c.get("combined_score", c.get("similarity", 0.5))
        return candidates[:top_k]

    logger.info(f"[Reranker] 开始重排序 | query='{query[:40]}...' | 候选={len(candidates)}条")

    scored = []
    for i, doc in enumerate(candidates):
        score = _score_relevance(query, doc["content"], doc.get("title", ""), i)
        doc["rerank_score"] = score
        scored.append(doc)

    # 按重排序得分降序
    scored.sort(key=lambda x: x["rerank_score"], reverse=True)

    # 融合原始分与重排序分（加权平均，重排序权重 0.6）
    for doc in scored:
        orig = doc.get("combined_score", doc.get("similarity", 0.0))
        doc["final_score"] = round(0.6 * doc["rerank_score"] + 0.4 * orig, 4)

    scored.sort(key=lambda x: x["final_score"], reverse=True)

    result = scored[:top_k]
    logger.info(f"[Reranker] 重排序完成 | 返回 {len(result)} 条")
    return result


# ====================================================================
# LLM 逐对打分
# ====================================================================

_llm_instance = None


def _get_llm():
    """延迟获取 LLM 实例"""
    global _llm_instance
    if _llm_instance is None:
        from langchain_openai import ChatOpenAI
        from utils.config import settings

        _llm_instance = ChatOpenAI(
            model="qwen-turbo",
            api_key=settings.DASHSCOPE_API_KEY or settings.QWEN_API_KEY,
            base_url=settings.QWEN_BASE_URL,
            temperature=0.1,
            max_tokens=128,
        )
    return _llm_instance


_RERANK_PROMPT = """你是一个搜索结果相关性评估专家。
请判断以下「文档」是否与「查询」相关。

打分标准（仅返回一个 0-10 的整数）：
  0-2: 完全不相关
  3-5: 部分相关，但不是用户想要的内容
  6-8: 相关，包含了用户查询所需的信息
  9-10: 高度相关，直接回答了用户查询的核心问题

查询：{query}

文档标题：{title}

文档内容（前 200 字）：
{content}

仅返回一个 0-10 的整数，不要其他内容。"""


def _score_relevance(query: str, content: str, title: str, idx: int) -> float:
    """用 LLM 评估单条文档与查询的相关性分数 (0-1)"""
    try:
        llm = _get_llm()
        truncated = content[:200]
        prompt = _RERANK_PROMPT.format(query=query, title=title or "（无标题）", content=truncated)

        resp = llm.invoke(prompt)
        raw = resp.content.strip() if resp.content else "0"

        # 提取数字
        score = 0
        for token in raw.split():
            try:
                score = int(token)
                break
            except ValueError:
                continue

        score = max(0, min(score, 10))
        logger.debug(f"[Reranker] 文档 #{idx} 得分: {score}/10")
        return score / 10.0

    except Exception as e:
        logger.warning(f"[Reranker] 打分失败 #{idx}: {e}")
        # 降级：使用原始 combined_score
        return 0.5


# ====================================================================
# 批量重排序（合并调用，减少 LLM 请求次数）
# ====================================================================

_BATCH_PROMPT = """你是一个搜索结果相关性评估专家。
有 {n} 条文档需要评估与以下查询的相关性。

查询：{query}

请对每条文档给出 0-10 的整数相关性分数。
分数含义：
  0-2: 完全不相关
  3-5: 部分相关
  6-8: 相关
  9-10: 高度相关

以 JSON 格式输出：{{"scores": [3, 7, ...]}}

文档列表：
{items}
"""


def rerank_batch(
    query: str,
    candidates: List[Dict[str, Any]],
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """批量版本的重排序（一次 LLM 调用打分所有候选）

    适用于候选数较少（<=10）的场景，减少 LLM 调用次数。
    """
    if not candidates:
        return []

    if len(candidates) <= 2:
        for c in candidates:
            c["rerank_score"] = c.get("combined_score", c.get("similarity", 0.5))
        return candidates[:top_k]

    logger.info(f"[Reranker] 批量重排序 | query='{query[:40]}...' | 候选={len(candidates)}条")

    items_lines = []
    for i, d in enumerate(candidates):
        c = d.get("content", "")[:150].replace("\n", " ")
        t = d.get("title", "") or "（无标题）"
        items_lines.append(f"[{i}] 标题: {t} | 内容: {c}")

    prompt = _BATCH_PROMPT.format(
        query=query,
        n=len(candidates),
        items="\n".join(items_lines),
    )

    scored = []
    try:
        llm = _get_llm()
        resp = llm.invoke(prompt)
        raw = resp.content.strip() if resp.content else "{}"
        # 清理可能的 markdown
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1].rsplit("\n", 1)[0].strip()
        data = json.loads(raw)
        scores = data.get("scores", [])
        for i, doc in enumerate(candidates):
            s = scores[i] if i < len(scores) else 5
            s = max(0, min(int(s), 10)) / 10.0
            doc["rerank_score"] = s
            scored.append(doc)
    except Exception as e:
        logger.warning(f"[Reranker] 批量打分失败: {e}, 回退到逐条打分")
        return rerank(query, candidates, top_k)

    for doc in scored:
        orig = doc.get("combined_score", doc.get("similarity", 0.0))
        doc["final_score"] = round(0.6 * doc["rerank_score"] + 0.4 * orig, 4)

    scored.sort(key=lambda x: x["final_score"], reverse=True)
    result = scored[:top_k]
    logger.info(f"[Reranker] 批量重排序完成 | 返回 {len(result)} 条")
    return result