import os

import redis
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from config import REDIS_DB, REDIS_HOST, REDIS_PORT

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


_ENV = os.getenv("ENV", "").lower()
_DATABASE_URL = os.getenv("DATABASE_URL")

if not _DATABASE_URL:
    if _ENV in ("test", "dev", "development", "local"):
        _DATABASE_URL = "sqlite:///./shortener.db"
    else:
        raise RuntimeError(
            "DATABASE_URL must be set. "
            "Set ENV=dev for local development with SQLite, "
            "or provide DATABASE_URL (Postgres) in production."
        )

_connect_args = {}
if _DATABASE_URL.startswith("sqlite"):
    _connect_args["check_same_thread"] = False

engine = create_engine(
    _DATABASE_URL,
    connect_args=_connect_args,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    db=REDIS_DB,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=5,
)


def get_db():
    """Yield a database session and close it after use."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()