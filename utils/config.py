from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path


class Settings(BaseSettings):
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "douyin_crew"

    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: str = ""

    # DeepSeek
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_API_BASE: str = "https://api.deepseek.com"

    # DashScope / 阿里云百炼
    DASHSCOPE_API_KEY: str = ""
    QWEN_API_KEY: str = ""
    QWEN_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    QWEN_MODEL: str = "qwen-flash"
    QWEN_LONG_MODEL: str = "qwen-long"

    # LangSmith 监控
    LANGCHAIN_TRACING_V2: bool = True
    LANGCHAIN_ENDPOINT: str = "https://api.smith.langchain.com"
    LANGCHAIN_API_KEY: str = ""
    LANGCHAIN_PROJECT: str = "douyin-crew"

    DOUYIN_COOKIE: str = ""

    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    API_SECRET_KEY: str = "your_secret_key"

    VIDEO_STORAGE_PATH: Path = Path("./data/videos")
    PDF_STORAGE_PATH: Path = Path("./data/pdfs")
    MODEL_CACHE_PATH: Path = Path("./data/models")

    CRAWL_INTERVAL: int = 3600
    MAX_RETRY: int = 3
    TIMEOUT: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_file_encoding="utf-8")


settings = Settings()

# 自动填充 DASHSCOPE_API_KEY
if not settings.DASHSCOPE_API_KEY and settings.QWEN_API_KEY:
    settings.DASHSCOPE_API_KEY = settings.QWEN_API_KEY


def get_chat_model():
    """获取标准聊天模型（qwen-flash，测试阶段使用，性价比高）"""
    from langchain_openai import ChatOpenAI

    if settings.DASHSCOPE_API_KEY:
        return ChatOpenAI(
            model="qwen-flash",
            api_key=settings.DASHSCOPE_API_KEY,
            base_url=settings.QWEN_BASE_URL,
            temperature=0,
        )
    raise ValueError(
        "未配置 DASHSCOPE_API_KEY，请在 .env 中设置"
    )


def get_rag_model():
    """获取 RAG 检索问答模型（qwen3.5-flash，适合检索+推理的复合任务）

    rag_agent 需要较强的推理能力来理解用户问题并整合检索结果，
    因此使用 qwen3.5-flash 而非最轻量模型。
    """
    from langchain_openai import ChatOpenAI

    if settings.DASHSCOPE_API_KEY:
        return ChatOpenAI(
            model="qwen3.5-flash",
            api_key=settings.DASHSCOPE_API_KEY,
            base_url=settings.QWEN_BASE_URL,
            temperature=0,
        )
    return get_chat_model()


def get_postgres_url() -> str:
    return f"postgresql+pg8000://{settings.POSTGRES_USER}:{settings.POSTGRES_PASSWORD}@{settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}/{settings.POSTGRES_DB}"

def get_redis_url() -> str:
    if settings.REDIS_PASSWORD:
        return f"redis://:{settings.REDIS_PASSWORD}@{settings.REDIS_HOST}:{settings.REDIS_PORT}"
    return f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}"