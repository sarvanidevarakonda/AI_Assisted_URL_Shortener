import logging
import sys
import json
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from database import Base, engine
from app.worker.click_worker import ClickFlushWorker
from app.api import routes_urls, routes_analytics, routes_health


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "level": record.levelname, "logger": record.name,
            "message": record.getMessage(), "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


logger = logging.getLogger("url_shortener")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


@asynccontextmanager
async def lifespan(_: FastAPI):
    worker = None
    if os.getenv("DISABLE_BACKGROUND_WORKER", "").lower() not in ("1", "true", "yes"):
        worker = ClickFlushWorker()
        worker.start()
        logger.info("background worker started")
    else:
        logger.info("background worker disabled via DISABLE_BACKGROUND_WORKER")
    logger.info("app startup complete")
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()
            logger.info("background worker stopped")
        logger.info("app shutdown complete")


app = FastAPI(lifespan=lifespan)

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
limiter = Limiter(key_func=get_remote_address, storage_uri=redis_url)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(routes_health.router)
app.include_router(routes_analytics.router)
app.include_router(routes_urls.router)