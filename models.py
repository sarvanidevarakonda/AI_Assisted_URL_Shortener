from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, func, UniqueConstraint

from database import Base


class APIKey(Base):
    """Stores hashed API keys for owner authentication."""
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True)
    key_hash = Column(String(64), unique=True, index=True, nullable=False)
    owner_id = Column(String(64), index=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class URLMapping(Base):
    """Store an original URL and its shortened code."""
    __tablename__ = "url_mappings"

    id = Column(Integer, primary_key=True)
    original_url = Column(String, nullable=False, index=True)
    short_code = Column(String, nullable=False, unique=True, index=True)
    owner_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    click_count = Column(Integer, default=0)

    # A specific URL can only be shortened once per owner
    __table_args__ = (UniqueConstraint('original_url', 'owner_id', name='uq_url_owner'),)


class ClickEvent(Base):
    """Idempotency ledger: one row per stream message id, ever."""
    __tablename__ = "click_events"

    msg_id = Column(String(64), primary_key=True)
    short_code = Column(String(16), index=True)
    processed_at = Column(DateTime(timezone=True), server_default=func.now())