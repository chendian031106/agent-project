"""
降级策略模块

解决接口超时、风控、模型报错等异常场景。
主流程/依赖服务挂了、超时、报错时，放弃高精度方案，用低成本简化方案兜底，
保证系统不崩溃、不抛 500 错误。

核心组件：
  1. CircuitBreaker — 断路器（跟踪失败次数，自动断开/半开/闭合）
  2. safe_call — 统一安全调用包装（try → 降级 → 不走异常）
  3. 各模块降级兜底函数
"""

import asyncio
import functools
import time
from enum import Enum
from typing import Any, Callable, Dict, Optional, Tuple, TypeVar

from utils.logger import logger

F = TypeVar("F", bound=Callable[..., Any])


# ====================================================================
# 断路器状态
# ====================================================================

class CircuitState(str, Enum):
    CLOSED = "closed"       # 正常
    OPEN = "open"           # 断开（不调用）
    HALF_OPEN = "half_open" # 半开（试探性调用）


class CircuitBreaker:
    """断路器

    当连续失败次数超过阈值时断开电路，不再调用目标函数。
    经过恢复时间后进入半开状态，允许一次试探调用。
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout

        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.last_failure_time = 0.0

    def call(self, func: Callable, *args, **kwargs) -> Any:
        """安全调用目标函数，由断路器保护"""
        if self.state == CircuitState.OPEN:
            if time.time() - self.last_failure_time >= self.recovery_timeout:
                logger.info(f"[CircuitBreaker:{self.name}] OPEN → HALF_OPEN（恢复超时到期）")
                self.state = CircuitState.HALF_OPEN
            else:
                raise CircuitBreakerOpenError(f"断路器 {self.name} 已断开")

        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise

    async def async_call(self, func, *args, **kwargs) -> Any:
        """异步安全调用"""
        if self.state == CircuitState.OPEN:
            if time.time() - self.last_failure_time >= self.recovery_timeout:
                logger.info(f"[CircuitBreaker:{self.name}] OPEN → HALF_OPEN（恢复超时到期）")
                self.state = CircuitState.HALF_OPEN
            else:
                raise CircuitBreakerOpenError(f"断路器 {self.name} 已断开")

        try:
            result = await func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise

    def _on_success(self):
        self.failure_count = 0
        if self.state == CircuitState.HALF_OPEN:
            logger.info(f"[CircuitBreaker:{self.name}] HALF_OPEN → CLOSED（试探成功）")
        self.state = CircuitState.CLOSED

    def _on_failure(self):
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.failure_threshold:
            logger.warning(
                f"[CircuitBreaker:{self.name}] CLOSED → OPEN "
                f"（连续失败 {self.failure_count} 次）"
            )
            self.state = CircuitState.OPEN

    def reset(self):
        """手动重置断路器"""
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        logger.info(f"[CircuitBreaker:{self.name}] 手动重置为 CLOSED")

    def __repr__(self):
        return (
            f"CircuitBreaker({self.name}, "
            f"state={self.state.value}, "
            f"failures={self.failure_count}/{self.failure_threshold})"
        )


class CircuitBreakerOpenError(Exception):
    """断路器断开异常"""
    pass


# ====================================================================
# 全局断路器注册表
# ====================================================================

_circuit_breakers: Dict[str, CircuitBreaker] = {}


def get_breaker(name: str, failure_threshold: int = 3, recovery_timeout: float = 30.0) -> CircuitBreaker:
    """获取或创建断路器"""
    if name not in _circuit_breakers:
        _circuit_breakers[name] = CircuitBreaker(name, failure_threshold, recovery_timeout)
    return _circuit_breakers[name]


# ====================================================================
# 超时包装
# ====================================================================

class TimeoutError_(Exception):
    """超时异常"""
    pass


def with_timeout(timeout: float):
    """同步函数超时装饰器"""
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(func, *args, **kwargs)
                try:
                    return future.result(timeout=timeout)
                except concurrent.futures.TimeoutError:
                    raise TimeoutError_(f"函数 {func.__name__} 执行超时 ({timeout}s)")
        return wrapper
    return decorator


async def async_with_timeout(func, timeout: float, *args, **kwargs):
    """异步函数超时包装"""
    try:
        return await asyncio.wait_for(func(*args, **kwargs), timeout=timeout)
    except asyncio.TimeoutError:
        raise TimeoutError_(f"异步函数 {func.__name__} 执行超时 ({timeout}s)")


# ====================================================================
# 统一安全调用包装
# ====================================================================

DegradeResult = Tuple[bool, Any]
""" (success: bool, data_or_fallback: Any) """


def safe_call(
    func: Callable,
    fallback: Any = None,
    timeout: Optional[float] = None,
    breaker_name: Optional[str] = None,
    log_prefix: str = "",
    args: tuple = (),
    **kwargs,
) -> DegradeResult:
    """统一安全调用包装

    按顺序尝试：
    1. 断路器检查（如果指定）
    2. 超时检查（如果指定）
    3. 正常调用
    4. 任意异常 → 返回降级结果

    Args:
        func: 目标函数
        fallback: 降级返回值
        timeout: 超时秒数
        breaker_name: 断路器名称（可选）
        log_prefix: 日志前缀
        args: 传给 func 的位置参数（tuple）
        **kwargs: 传给 func 的关键字参数

    Returns:
        (success, data_or_fallback)
    """
    prefix = log_prefix or func.__name__

    # 1. 断路器检查
    if breaker_name:
        breaker = get_breaker(breaker_name)
        try:
            result = breaker.call(func, *args, **kwargs)
            return (True, result)
        except CircuitBreakerOpenError:
            logger.warning(f"[Degrade:{prefix}] 断路器已断开，使用降级方案")
            return (False, _run_fallback(prefix, fallback))

    # 2. 超时包装
    if timeout:
        wrapped = with_timeout(timeout)(func)
    else:
        wrapped = func

    # 3. 正常调用
    try:
        result = wrapped(*args, **kwargs)
        return (True, result)
    except TimeoutError_ as e:
        logger.warning(f"[Degrade:{prefix}] 超时: {e}")
        if breaker_name:
            get_breaker(breaker_name)._on_failure()
        return (False, _run_fallback(prefix, fallback))
    except Exception as e:
        logger.warning(f"[Degrade:{prefix}] 异常: {type(e).__name__}: {e}")
        if breaker_name:
            get_breaker(breaker_name)._on_failure()
        return (False, _run_fallback(prefix, fallback))


async def safe_async_call(
    func,
    fallback: Any = None,
    timeout: Optional[float] = None,
    breaker_name: Optional[str] = None,
    log_prefix: str = "",
    *args,
    **kwargs,
) -> DegradeResult:
    """异步版本的安全调用包装"""
    prefix = log_prefix or getattr(func, "__name__", "unknown")

    if breaker_name:
        breaker = get_breaker(breaker_name)
        try:
            result = await breaker.async_call(func, *args, **kwargs)
            return (True, result)
        except CircuitBreakerOpenError:
            logger.warning(f"[Degrade:{prefix}] 断路器已断开，使用降级方案")
            return (False, _run_fallback(prefix, fallback))

    try:
        if timeout:
            result = await async_with_timeout(lambda: func(*args, **kwargs), timeout)
        else:
            result = await func(*args, **kwargs)
        return (True, result)
    except (TimeoutError_, asyncio.TimeoutError) as e:
        logger.warning(f"[Degrade:{prefix}] 超时: {e}")
        if breaker_name:
            get_breaker(breaker_name)._on_failure()
        return (False, _run_fallback(prefix, fallback))
    except Exception as e:
        logger.warning(f"[Degrade:{prefix}] 异常: {type(e).__name__}: {e}")
        if breaker_name:
            get_breaker(breaker_name)._on_failure()
        return (False, _run_fallback(prefix, fallback))


# ====================================================================
# 各模块降级兜底函数
# ====================================================================

def _run_fallback(prefix: str, fallback: Any) -> Any:
    """执行降级方案：如果 fallback 是 callable 则调用它"""
    if callable(fallback):
        try:
            return fallback()
        except Exception as e:
            logger.error(f"[Degrade:{prefix}] 降级方案也失败: {e}")
            return None
    return fallback


# ---- 爬虫降级 ----

def degrade_crawler(url: str = "", keyword: str = "") -> dict:
    """爬虫服务不可用时的降级方案"""
    logger.info(f"[Degrade:crawler] 使用降级方案 | url={url[:60] if url else ''} | keyword={keyword}")
    return {
        "success": False,
        "degraded": True,
        "message": "视频爬取服务暂时不可用，请稍后再试。",
        "data": [],
    }


# ---- RAG 检索降级 ----

def degrade_rag_search(query: str = "") -> dict:
    """RAG 检索不可用时的降级方案"""
    logger.info(f"[Degrade:rag] 使用降级方案 | query={query}")
    return {
        "success": False,
        "degraded": True,
        "message": "知识库检索服务暂时不可用",
        "results": [],
        "fallback_answer": f"抱歉，知识库暂时无法访问。关于「{query}」的问题，请稍后再查询。",
    }


# ---- 意图分类降级 ----

def degrade_intent_classifier(user_input: str = "") -> dict:
    """意图分类不可用时的降级方案（直接返回 unknown）"""
    logger.info(f"[Degrade:intent] 使用降级方案 | input={user_input[:40]}")
    from tools.intent_classifier import IntentType, IntentResult
    return IntentResult(
        intent=IntentType.UNKNOWN,
        confidence=0.0,
        clarification_question="系统正在忙，请稍后再试。",
    )


# ---- LLM 调用降级 ----

def degrade_llm_call(task: str = "") -> dict:
    """LLM 不可用时的降级方案"""
    logger.info(f"[Degrade:llm] 使用降级方案")
    return {
        "success": False,
        "degraded": True,
        "message": "AI 模型服务暂时不可用，请稍后再试。",
        "output": "系统正在升级中，暂时无法处理复杂的分析任务。",
    }


# ---- 综合降级响应 ----

def degraded_response(
    service: str,
    user_message: str,
    details: Optional[Dict] = None,
) -> dict:
    """统一的降级响应格式"""
    logger.info(f"[Degrade] 返回降级响应 | service={service}")
    return {
        "success": False,
        "degraded": True,
        "service": service,
        "message": f"「{service}」服务暂时不可用，已启用降级策略",
        "user_message": user_message,
        "details": details or {},
    }