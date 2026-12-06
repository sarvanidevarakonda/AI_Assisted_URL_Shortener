from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session
from sqlalchemy import text, func
import logging

from app.db.session import get_db, redis_client
from app.db.models import URLMapping
from app.worker.utils import _redis_call_with_timeout
from app.worker.click_worker import STREAM_KEY

logger = logging.getLogger("url_shortener")
router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    db_ok = False
    redis_ok = False

    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        logger.warning(f"ready db_check_failed type={type(exc).__name__}")

    # _redis_call_with_timeout already logs + returns None on failure.
    ping_res = _redis_call_with_timeout(redis_client.ping, timeout=1.0)
    redis_ok = bool(ping_res)

    status = "ok" if (db_ok and redis_ok) else "degraded"
    return {"status": status, "db": db_ok, "redis": redis_ok}


@router.get("/metrics")
def metrics(db: Session = Depends(get_db)):
    lines = []

    try:
        total = db.query(URLMapping).count()
        lines.append("# HELP shortener_urls_total Total number of short URLs created")
        lines.append("# TYPE shortener_urls_total counter")
        lines.append(f"shortener_urls_total {total}")

        total_clicks = db.query(func.sum(URLMapping.click_count)).scalar() or 0
        lines.append("# HELP shortener_clicks_persisted_total Persisted click count across all URLs")
        lines.append("# TYPE shortener_clicks_persisted_total counter")
        lines.append(f"shortener_clicks_persisted_total {int(total_clicks)}")
    except Exception as exc:
        logger.error(f"metrics db_query_failed type={type(exc).__name__}")
        lines.append("# HELP shortener_urls_total Total number of short URLs created")
        lines.append("shortener_urls_total 0")

    depth = _redis_call_with_timeout(redis_client.xlen, STREAM_KEY, timeout=1.0)
    depth = int(depth) if depth is not None else 0
    lines.append("# HELP shortener_click_queue_depth Pending clicks not yet flushed to the DB")
    lines.append("# TYPE shortener_click_queue_depth gauge")
    lines.append(f"shortener_click_queue_depth {depth}")

    ping_res = _redis_call_with_timeout(redis_client.ping, timeout=1.0)
    redis_up = 1 if ping_res else 0
    lines.append("# HELP shortener_redis_up 1 if Redis is reachable, 0 otherwise")
    lines.append("# TYPE shortener_redis_up gauge")
    lines.append(f"shortener_redis_up {redis_up}")

    return PlainTextResponse(
        "\n".join(lines) + "\n", media_type="text/plain; version=0.0.4"
    )