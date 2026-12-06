import hashlib
import os
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from models import APIKey


_ENV = os.getenv("ENV", "").lower()
PEPPER = os.getenv("API_KEY_PEPPER")
if not PEPPER:
    if _ENV in ("test", "dev", "development", "local"):
        PEPPER = "dev-pepper-change-me"
    else:
        raise RuntimeError(
            "API_KEY_PEPPER must be set. "
            "Set ENV=dev (or ENV=test) for local development, "
            "or provide API_KEY_PEPPER in production."
        )


class Principal:
    def __init__(self, owner_id: str):
        self.owner_id = owner_id


def _hash(key: str) -> str:
    return hashlib.sha256((PEPPER + key).encode()).hexdigest()


def require_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    db: Session = Depends(get_db),
) -> Principal:
    if not x_api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing API key")

    h = _hash(x_api_key)
    row = db.query(APIKey).filter_by(key_hash=h).first()

    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")

    return Principal(row.owner_id)