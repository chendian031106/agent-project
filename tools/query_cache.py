"""
查询缓存模块 — LRU 缓存 + TTL 过期

对常见问题的检索结果进行缓存，避免重复调用 LLM 嵌入和重排序。
缓存策略：
  - LRU 淘汰：超过最大容量时淘汰最久未使用的条目
  - TTL 过期：每个条目有过期时间（默认 5 分钟）
  - 线程安全：使用 threading.Lock
"""

import hashlib
import json
import threading
import time
from typing import Any, Dict, List, Optional, Tuple


class QueryCache:
    """查询结果缓存（LRU + TTL）

    用法:
        cache = QueryCache(max_size=100, ttl=300)
        cache.put("key", results)
        results = cache.get("key")  # None if miss or expired
    """

    def __init__(self, max_size: int = 200, ttl: int = 300):
        """
        Args:
            max_size: 最大缓存条目数（默认 200）
            ttl: 过期时间秒数（默认 300 = 5 分钟）
        """
        self._max_size = max_size
        self._ttl = ttl
        self._cache: Dict[str, Tuple[float, Any]] = {}  # key -> (expire_time, value)
        self._access_order: List[str] = []  # LRU 顺序（最早访问的在前面）
        self._lock = threading.Lock()

    # ---- 公开接口 ----

    def get(self, key: str) -> Optional[Any]:
        """获取缓存值，不存在或已过期返回 None"""
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None

            expire_time, value = entry
            if time.time() > expire_time:
                self._evict(key)
                return None

            # 更新 LRU 顺序
            self._touch(key)
            return value

    def put(self, key: str, value: Any) -> None:
        """存入缓存"""
        with self._lock:
            expire_time = time.time() + self._ttl
            self._cache[key] = (expire_time, value)
            self._touch(key)
            self._maybe_evict()

    def delete(self, key: str) -> None:
        """删除缓存条目"""
        with self._lock:
            self._evict(key)

    def clear(self) -> None:
        """清空所有缓存"""
        with self._lock:
            self._cache.clear()
            self._access_order.clear()

    @property
    def size(self) -> int:
        """当前缓存条目数"""
        return len(self._cache)

    @property
    def stats(self) -> Dict[str, Any]:
        """缓存统计信息"""
        with self._lock:
            return {
                "size": len(self._cache),
                "max_size": self._max_size,
                "ttl": self._ttl,
                "usage_ratio": round(len(self._cache) / max(self._max_size, 1), 2),
            }

    # ---- 内部方法 ----

    def _touch(self, key: str) -> None:
        """将 key 移到访问顺序末尾（最近使用）"""
        if key in self._access_order:
            self._access_order.remove(key)
        self._access_order.append(key)

    def _evict(self, key: str) -> None:
        """移除指定 key"""
        self._cache.pop(key, None)
        if key in self._access_order:
            self._access_order.remove(key)

    def _maybe_evict(self) -> None:
        """超过最大容量时淘汰最久未使用的条目"""
        while len(self._cache) > self._max_size:
            # 查找过期条目优先淘汰
            now = time.time()
            expired_key = None
            for k, (exp, _) in self._cache.items():
                if now > exp:
                    expired_key = k
                    break

            if expired_key:
                self._evict(expired_key)
                continue

            # 无过期条目，淘汰最早访问的（LRU 策略）
            if self._access_order:
                oldest = self._access_order[0]
                self._evict(oldest)

    # ---- 静态方法：构建缓存 key ----

    @staticmethod
    def build_key(
        query: str,
        top_k: int = 5,
        author: str = "",
        tags: Optional[List[str]] = None,
        video_id: str = "",
    ) -> str:
        """根据搜索参数生成缓存 key"""
        raw = f"{query}|{top_k}|{author}|{video_id}|{json.dumps(tags or [], sort_keys=True)}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()


# ====================================================================
# 全局单例
# ====================================================================

_query_cache = None


def get_cache() -> QueryCache:
    """获取全局缓存实例"""
    global _query_cache
    if _query_cache is None:
        _query_cache = QueryCache(max_size=200, ttl=300)
    return _query_cache


def cached_search(func):
    """搜索函数缓存装饰器

    自动按 (query, top_k, author, tags) 计算缓存 key，
    命中直接返回，未命中调用函数并缓存结果。

    用法:
        @cached_search
        def my_search(query, top_k=5, author="", tags=None):
            ...
    """
    def wrapper(query, top_k=5, author="", tags=None, **kwargs):
        cache = get_cache()
        key = QueryCache.build_key(query, top_k, author, tags)

        cached = cache.get(key)
        if cached is not None:
            return cached

        result = func(query, top_k=top_k, author=author, tags=tags, **kwargs)
        cache.put(key, result)
        return result

    return wrapper