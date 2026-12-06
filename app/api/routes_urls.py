from app.security.url_validator import validate_url, URLValidationError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
import secrets
import string
import logging
import os

from app.db.session import get_db, redis_client
from app.db.models import URLMapping
from app.schemas import URLRequest, URLResponse
from app.worker.utils import _redis_call_with_timeout
from app.worker.click_worker import STREAM_KEY as CLICK_QUEUE_KEY
from app.repositories.click_event_repo import increment_click_direct
from app.security.redaction import redact_url
from app.security.auth import Principal, require_api_key
from config import BASE_URL, CACHE_TTL_SECONDS, RATE_LIMIT_SHORTEN

logger = logging.getLogger("url_shortener")
router = APIRouter()

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
limiter = Limiter(key_func=get_remote_address, storage_uri=redis_url)


def _build_url_response(mapping: URLMapping) -> URLResponse:
    return URLResponse(
        short_code=mapping.short_code,
        short_url=f"{BASE_URL}/{mapping.short_code}",
        original_url=mapping.original_url,
    )


def _record_click_fallback(db: Session, short_code: str, context: str) -> None:
    """Best-effort DB increment when Redis enqueue fails.

    The redirect is the primary job — a DB failure here must NOT turn a
    valid redirect into a 500. Log and move on.
    """
    try:
        increment_click_direct(db, short_code)
        db.commit()
        logger.info(f"redirect {context}_db_fallback code={short_code}")
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error(f"redirect {context}_fallback_failed code={short_code} type={type(exc).__name__}")


@router.post(
    "/shorten",
    response_model=URLResponse,
    responses={
        400: {"description": "Invalid or unsafe URL"},
        422: {"description": "Malformed request body"},
        429: {"description": "Rate limit exceeded"},
        401: {"description": "Missing or invalid API key"},
        500: {"description": "Database error or unable to generate a unique code"},
    },
)
@limiter.limit(RATE_LIMIT_SHORTEN)
def shorten_url(
    request: Request,
    url_request: URLRequest,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_api_key),
) -> URLResponse:
    """Create a short URL or return the existing mapping for the original URL."""
    try:
        normalized_url = validate_url(url_request.original_url)
    except URLValidationError as exc:
        logger.info(f"shorten url_rejected reason={exc}")
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        existing_mapping = (
            db.query(URLMapping)
            .filter(
                URLMapping.original_url == normalized_url,
                URLMapping.owner_id == principal.owner_id,
            )
            .first()
        )
        if existing_mapping is not None:
            logger.info(f"shorten existing code={existing_mapping.short_code} url={redact_url(existing_mapping.original_url)}")
            return _build_url_response(existing_mapping)

        alphabet = string.ascii_letters + string.digits
        for attempt in range(3):
            mapping = URLMapping(
                original_url=normalized_url,
                short_code="".join(secrets.choice(alphabet) for _ in range(6)),
                owner_id=principal.owner_id,
            )
            db.add(mapping)
            try:
                db.commit()
                db.refresh(mapping)
                logger.info(f"shorten created code={mapping.short_code} url={redact_url(mapping.original_url)}")
                return _build_url_response(mapping)
            except IntegrityError:
                db.rollback()
                existing = (
                    db.query(URLMapping)
                    .filter(
                        URLMapping.original_url == normalized_url,
                        URLMapping.owner_id == principal.owner_id,
                    )
                    .first()
                )
                if existing is not None:
                    logger.info(f"shorten race_recovered code={existing.short_code}")
                    return _build_url_response(existing)

        raise HTTPException(
            status_code=500,
            detail="Unable to generate a unique short code",
        )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error(f"shorten db_error type={type(exc).__name__}")
        raise HTTPException(status_code=500, detail="Database error") from exc


@router.get(
    "/{short_code}",
    responses={
        307: {"description": "Redirect to the original URL"},
        404: {"description": "Short URL not found"},
    },
)
def redirect_to_original(short_code: str, db: Session = Depends(get_db)) -> RedirectResponse:
    """Redirect to the original URL and record a click event. (No API key required)."""
    try:
        cache_key = f"url:{short_code}"
        cached_url = _redis_call_with_timeout(redis_client.get, cache_key, timeout=1.0)

        if cached_url is not None:
            xadd_ok = _redis_call_with_timeout(
                redis_client.xadd,
                CLICK_QUEUE_KEY,
                {"code": short_code},
                maxlen=100_000,
                approximate=True,
                timeout=1.0,
            )

            if xadd_ok is None:
                # Redis enqueue failed — best-effort DB increment, never 500.
                _record_click_fallback(db, short_code, "cache_hit")
            else:
                logger.info(f"redirect cache_hit code={short_code}")

            return RedirectResponse(url=cached_url, status_code=307)

        mapping = (
            db.query(URLMapping)
            .filter(URLMapping.short_code == short_code)
            .first()
        )
        if mapping is None:
            logger.info(f"redirect not_found code={short_code}")
            raise HTTPException(status_code=404, detail="Short URL not found")

        _redis_call_with_timeout(
            redis_client.set,
            cache_key,
            mapping.original_url,
            ex=CACHE_TTL_SECONDS,
            timeout=1.0,
        )

        xadd_ok = _redis_call_with_timeout(
            redis_client.xadd,
            CLICK_QUEUE_KEY,
            {"code": short_code},
            maxlen=100_000,
            approximate=True,
            timeout=1.0,
        )

        if xadd_ok is None:
            _record_click_fallback(db, short_code, "cache_miss")
        else:
            logger.info(f"redirect cache_miss code={short_code}")

        return RedirectResponse(url=mapping.original_url, status_code=307)

    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error(f"redirect db_error type={type(exc).__name__}")
        raise HTTPException(status_code=500, detail="Database error") from exc