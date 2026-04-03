"""Application settings loaded from environment variables."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Global application settings, read from .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── Application ──────────────────────────────────────────────
    app_name: str = "zhijiao-lingxi"
    debug: bool = False
    log_level: str = "INFO"

    # ── LLM ─────────────────────────────────────────────────────
    llm_provider: str = "deepseek"
    llm_model: str = "deepseek-chat"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_fallback_model: str = ""
    llm_fallback_base_url: str = ""
    llm_fallback_api_key: str = ""

    # ── Resource Agent LLM (留空则复用主 LLM) ──────────────────
    resource_llm_model: str = ""    # 留空则复用 llm_model (DeepSeek)
    resource_llm_api_key: str = ""  # 留空则复用 llm_api_key
    resource_llm_base_url: str = "" # 留空则复用 llm_base_url

    # ── Rerank ────────────────────────────────────────────────
    rerank_api_url: str = "https://api.siliconflow.cn/v1/rerank"
    rerank_model: str = "BAAI/bge-reranker-v2-m3"

    # ── Embedding ───────────────────────────────────────────────
    embedding_provider: str = "local"
    embedding_model: str = "BAAI/bge-m3"
    embedding_api_key: str = ""  # defaults to llm_api_key if empty
    embedding_base_url: str = ""  # defaults to llm_base_url if empty
    embedding_api_model: str = "BAAI/bge-m3"  # model name for API embedding

    # ── MySQL ────────────────────────────────────────────────────
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = "zhijiao_lingxi"

    @property
    def mysql_dsn(self) -> str:
        """SQLAlchemy async DSN for MySQL."""
        return (
            f"mysql+asyncmy://{self.mysql_user}:{self.mysql_password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}"
        )

    # ── MongoDB ──────────────────────────────────────────────────
    mongodb_url: str = "mongodb://localhost:27017"
    mongodb_database: str = "zhijiao_lingxi"

    # ── Neo4j ────────────────────────────────────────────────────
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""

    # ── Redis ────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"

    # ── ChromaDB ─────────────────────────────────────────────────
    chroma_persist_dir: str = "./data/chroma"

    # ── Data Storage ──────────────────────────────────────────────
    data_root: str = "D:/Coding/VSCodeProject/PythonCode/data/zhijiao-resources"

    @property
    def chroma_persist_path(self) -> Path:
        """Resolved absolute path for ChromaDB persistence directory."""
        return Path(self.CHROMA_DIR)

    # ── Global directories ──────────────────────────────────────

    @property
    def COURSES_DIR(self) -> str:
        """Root directory for all courses."""
        return os.path.join(self.data_root, "courses")

    @property
    def CHROMA_DIR(self) -> str:
        """ChromaDB persistence directory (global, uses metadata.course_id)."""
        return os.path.join(self.data_root, "chroma")

    @property
    def IMPORT_DIR(self) -> str:
        """Temporary import files directory."""
        return os.path.join(self.data_root, "imports")

    @property
    def EXPORT_DIR(self) -> str:
        """Global export files directory."""
        return os.path.join(self.data_root, "exports")

    # ── Course-level directories ────────────────────────────────

    def get_course_dir(self, course_id: str) -> str:
        """Get root directory for a specific course."""
        return os.path.join(self.COURSES_DIR, course_id)

    def get_course_resource_dir(self, course_id: str) -> str:
        """Get resource directory for a specific course."""
        return os.path.join(self.COURSES_DIR, course_id, "resources")

    def get_course_textbook_dir(self, course_id: str) -> str:
        """Get textbook directory for a specific course."""
        return os.path.join(self.COURSES_DIR, course_id, "textbook")

    def get_course_export_dir(self, course_id: str) -> str:
        """Get export directory for a specific course."""
        return os.path.join(self.COURSES_DIR, course_id, "exports")

    def get_shared_resource_dir(self) -> str:
        """Get shared resource directory across all courses."""
        return os.path.join(self.COURSES_DIR, "shared", "resources")

    # ── Directory initialization ────────────────────────────────

    def ensure_directories(self) -> None:
        """Ensure global directories exist. Called at app startup."""
        for d in [self.COURSES_DIR, self.CHROMA_DIR, self.IMPORT_DIR, self.EXPORT_DIR]:
            os.makedirs(d, exist_ok=True)
        shared = self.get_shared_resource_dir()
        for sub in ["documents", "ppt", "videos", "audio", "images"]:
            os.makedirs(os.path.join(shared, sub), exist_ok=True)

    def ensure_course_directories(self, course_id: str) -> None:
        """Ensure directory structure for a course exists."""
        course_dir = self.get_course_dir(course_id)
        os.makedirs(os.path.join(course_dir, "textbook"), exist_ok=True)
        os.makedirs(os.path.join(course_dir, "exports"), exist_ok=True)
        for sub in ["documents", "ppt", "videos", "audio", "images"]:
            os.makedirs(os.path.join(course_dir, "resources", sub), exist_ok=True)

    # ── JWT ──────────────────────────────────────────────────────
    jwt_secret_key: str = "your-jwt-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 1440  # 24 hours

    # ── MCP ──────────────────────────────────────────────────────
    mcp_enabled: bool = True

    # ── Tavily (web search) ─────────────────────────────────────
    tavily_api_key: str = ""

    # ── LangSmith ────────────────────────────────────────────────
    langsmith_tracing: bool = False
    langsmith_endpoint: str = "https://eu.api.smith.langchain.com"
    langsmith_api_key: str = ""
    langsmith_project: str = "zhijiao-lingxi"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings singleton."""
    return Settings()
