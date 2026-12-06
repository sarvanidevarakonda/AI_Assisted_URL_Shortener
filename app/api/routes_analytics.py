from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
import logging

from app.db.session import get_db, redis_client  # redis_client kept for test injection
from app.db.models import URLMapping
from app.schemas import AnalyticsResponse
from app.security.auth import Principal, require_api_key

logger = logging.getLogger("url_shortener")
router = APIRouter()


@router.get("/analytics/{short_code}", response_model=AnalyticsResponse)
def get_analytics(
    short_code: str,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_api_key),
):
    """Return analytics for a URL owned by the authenticated user."""
    try:
        url_mapping = (
            db.query(URLMapping)
            .filter(
                URLMapping.short_code == short_code,
                URLMapping.owner_id == principal.owner_id,
            )
            .first()
        )

        if not url_mapping:
            raise HTTPException(status_code=404, detail="Short URL not found")

        return AnalyticsResponse(
            original_url=url_mapping.original_url,
            short_code=url_mapping.short_code,
            click_count=url_mapping.click_count or 0,
            created_at=url_mapping.created_at,
        )

    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error(f"analytics db_error type={type(exc).__name__}")
        raise HTTPException(status_code=500, detail="Unable to retrieve analytics")