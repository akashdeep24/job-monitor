"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router
from app.database.database import init_db
from app.scheduler.jobs import start_scheduler, stop_scheduler

logger = logging.getLogger(__name__)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        force=True,
    )
    # httpx logs the full request URL, which would include the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    init_db()
    start_scheduler()
    logger.info("application_started")
    yield
    stop_scheduler()
    logger.info("application_stopped")


app = FastAPI(
    title="Job Monitor",
    summary="Discover job openings from configured sources and notify Telegram.",
    lifespan=lifespan,
)
app.include_router(router)
