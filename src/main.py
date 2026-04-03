"""FastAPI application entry point."""

from __future__ import annotations

import os

# Clear proxy env vars so httpx/openai connect directly
for _key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(_key, None)

import contextlib
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from src.api.router import register_routers
from src.config.settings import get_settings
from src.db.chroma import close_chroma, init_chroma
from src.db.mongodb import close_mongodb, init_mongodb
from src.db.mysql import close_mysql, init_mysql
from src.db.neo4j_client import close_neo4j, init_neo4j
from src.db.redis_client import close_redis, init_redis
from src.utils.exceptions import register_exception_handlers
from src.utils.logger import get_logger, setup_logging


def _configure_langsmith() -> None:
    """Export LangSmith env vars so LangChain picks them up automatically."""
    settings = get_settings()
    if settings.langsmith_tracing:
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGSMITH_ENDPOINT", settings.langsmith_endpoint)
        if settings.langsmith_api_key:
            os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key)
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialise and tear down all database connections."""
    setup_logging()
    logger = get_logger(__name__)

    _configure_langsmith()
    if os.environ.get("LANGSMITH_TRACING") == "true":
        logger.info("LangSmith tracing enabled (project=%s)", os.environ.get("LANGSMITH_PROJECT"))

    # Ensure data directories exist before DB init
    settings = get_settings()
    settings.ensure_directories()

    logger.info("Starting up — initialising connections …")

    await init_mysql()
    await init_mongodb()
    await init_neo4j()
    init_chroma()

    # Build BM25 sparse index from ChromaDB documents
    from src.rag.retriever import init_bm25_index
    await init_bm25_index()

    await init_redis()

    # Start APScheduler
    from src.services.scheduler_service import start_scheduler, stop_scheduler
    start_scheduler()
    logger.info("APScheduler started.")

    logger.info("All connections ready.")

    # Start MCP session managers if enabled
    if settings.mcp_enabled:
        from src.mcp_servers.knowledge_server import mcp as knowledge_mcp
        from src.mcp_servers.search_server import mcp as search_mcp
        from src.mcp_servers.web_search_server import mcp as web_search_mcp

        async with contextlib.AsyncExitStack() as stack:
            await stack.enter_async_context(search_mcp.session_manager.run())
            await stack.enter_async_context(knowledge_mcp.session_manager.run())
            await stack.enter_async_context(web_search_mcp.session_manager.run())
            logger.info("MCP session managers started.")
            yield
    else:
        yield

    logger.info("Shutting down — closing connections …")
    stop_scheduler()
    await close_mysql()
    await close_mongodb()
    await close_neo4j()
    close_chroma()
    await close_redis()
    logger.info("Shutdown complete.")


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

register_exception_handlers(app)
register_routers(app)

# Mount MCP servers as ASGI sub-apps
if settings.mcp_enabled:
    from src.mcp_servers.knowledge_server import mcp as knowledge_mcp
    from src.mcp_servers.search_server import mcp as search_mcp
    from src.mcp_servers.web_search_server import mcp as web_search_mcp

    app.mount("/mcp/search", search_mcp.streamable_http_app())
    app.mount("/mcp/knowledge", knowledge_mcp.streamable_http_app())
    app.mount("/mcp/web", web_search_mcp.streamable_http_app())
