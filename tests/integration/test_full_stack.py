import pytest
from sqlalchemy.orm import sessionmaker
from models import APIKey
from app.security.auth import _hash
from app.worker.click_worker import ClickFlushWorker
from app.db.models import URLMapping
from app.api import routes_urls
from redis.exceptions import ConnectionError as RedisConnectionError


# ═══════════════════════════════════════════════════════════════════
# Existing tests (unchanged)
# ═══════════════════════════════════════════════════════════════════

@pytest.mark.integration
def test_full_click_lifecycle(integration_client, real_db, real_redis):
    # 1. Create an API key in Postgres
    raw_key = "integration_test_key"
    real_db.add(APIKey(key_hash=_hash(raw_key), owner_id="integration_owner"))
    real_db.commit()
    headers = {"X-API-Key": raw_key}

    # 2. Shorten a URL
    resp = integration_client.post("/shorten", json={"original_url": "https://example.com/integration"}, headers=headers)
    assert resp.status_code == 200
    code = resp.json()["short_code"]

    # 3. Visit the URL (Redirect)
    redirect = integration_client.get(f"/{code}", follow_redirects=False)
    assert redirect.status_code == 307

    # 4. Verify the message is sitting in the real Redis Stream
    stream_len = real_redis.xlen("clicks:stream")
    assert stream_len == 1

    # 5. Manually run the worker to flush to Postgres
    TestSessionLocal = sessionmaker(bind=real_db.bind)
    worker = ClickFlushWorker(session_factory=TestSessionLocal)
    worker.run_once()

    # 6. Verify the Redis stream Pending list is empty (acked)
    pending_info = real_redis.xpending("clicks:stream", "click-workers")
    assert pending_info["pending"] == 0

    # 7. Check analytics via API (reads from Postgres)
    analytics = integration_client.get(f"/analytics/{code}", headers=headers)
    assert analytics.status_code == 200
    assert analytics.json()["click_count"] == 1


@pytest.mark.integration
def test_owner_scoping_real_db(integration_client, real_db):
    real_db.add(APIKey(key_hash=_hash("key_a"), owner_id="owner_a"))
    real_db.add(APIKey(key_hash=_hash("key_b"), owner_id="owner_b"))
    real_db.commit()

    resp = integration_client.post(
        "/shorten", json={"original_url": "https://example.com"}, headers={"X-API-Key": "key_a"}
    )
    code = resp.json()["short_code"]

    analytics = integration_client.get(f"/analytics/{code}", headers={"X-API-Key": "key_b"})
    assert analytics.status_code == 404


# ═══════════════════════════════════════════════════════════════════
# Reliability tests
# ═══════════════════════════════════════════════════════════════════

class _FailingXadd:
    """Wraps a real Redis client; xadd raises RedisConnectionError.
    The route's _redis_call_with_timeout swallows it and returns None,
    triggering the direct DB increment fallback."""
    def __init__(self, inner):
        self._inner = inner

    def xadd(self, *args, **kwargs):
        raise RedisConnectionError("simulated enqueue failure")

    def __getattr__(self, name):
        return getattr(self._inner, name)


@pytest.mark.integration
def test_cache_hit_enqueue_failure_falls_back_to_db(
    integration_client, real_db, real_redis, monkeypatch
):
    """Cache HIT + failing xadd => the click is still counted via direct DB increment."""
    raw_key = "fallback_key"
    real_db.add(APIKey(key_hash=_hash(raw_key), owner_id="fallback_owner"))
    real_db.commit()
    headers = {"X-API-Key": raw_key}

    resp = integration_client.post(
        "/shorten", json={"original_url": "https://example.com/fb"}, headers=headers,
    )
    assert resp.status_code == 200
    code = resp.json()["short_code"]

    # First GET: cache MISS → populates cache, enqueues click
    integration_client.get(f"/{code}", follow_redirects=False)

    # Reset so this test is self-contained: no stream, click_count=0
    real_redis.delete("clicks:stream")
    real_db.query(URLMapping).filter_by(short_code=code).update({"click_count": 0})
    real_db.commit()

    # Break xadd. Second GET is a cache HIT → must fall back to direct DB increment.
    monkeypatch.setattr(routes_urls, "redis_client", _FailingXadd(real_redis))

    r = integration_client.get(f"/{code}", follow_redirects=False)
    assert r.status_code == 307

    real_db.expire_all()
    row = real_db.query(URLMapping).filter_by(short_code=code).first()
    assert row is not None
    assert row.click_count == 1, "cache-hit enqueue failure must fall back to DB"


@pytest.mark.integration
def test_worker_does_not_ack_on_db_failure(real_db, real_redis, monkeypatch):
    """If the DB write throws, the stream entry must stay pending (not acked)."""
    import app.worker.click_worker as worker_module
    monkeypatch.setattr(worker_module, "redis_client", real_redis)

    real_redis.flushdb()

    real_db.add(URLMapping(
        short_code="db-fail-1",
        original_url="https://example.com/1",
        owner_id="owner-db-fail",
    ))
    real_db.commit()

    real_redis.xadd("clicks:stream", {"code": "db-fail-1"})

    def boom(*args, **kwargs):
        raise RuntimeError("simulated DB failure")
    monkeypatch.setattr("app.worker.click_worker.increment_click_idempotent", boom)

    TestSessionLocal = sessionmaker(bind=real_db.bind)
    ClickFlushWorker(session_factory=TestSessionLocal).run_once()

    pending = real_redis.xpending("clicks:stream", "click-workers")
    assert pending["pending"] == 1, "failed DB write must NOT ack the message"

    real_db.expire_all()
    row = real_db.query(URLMapping).filter_by(short_code="db-fail-1").first()
    assert row.click_count == 0


@pytest.mark.integration
def test_worker_recovery_after_crash(real_db, real_redis, monkeypatch):
    """A message left pending by a crashed worker is reclaimed and applied."""
    import app.worker.click_worker as worker_module
    monkeypatch.setattr(worker_module, "redis_client", real_redis)

    real_redis.flushdb()

    real_db.add(URLMapping(
        short_code="recov-1",
        original_url="https://example.com/r",
        owner_id="owner-recov",
    ))
    real_db.commit()

    TestSessionLocal = sessionmaker(bind=real_db.bind)
    worker = ClickFlushWorker(session_factory=TestSessionLocal, claim_idle_ms=0)
    worker._ensure_group()

    # Producer writes a message
    real_redis.xadd("clicks:stream", {"code": "recov-1"})

    # Simulate a crash: another consumer reads but never acks
    real_redis.xreadgroup(
        "click-workers", "crashed-consumer", {"clicks:stream": ">"}, count=10,
    )
    pending_before = real_redis.xpending("clicks:stream", "click-workers")
    assert pending_before["pending"] == 1

    # Recovery worker with min_idle_time=0 reclaims and processes
    worker.run_once()

    pending_after = real_redis.xpending("clicks:stream", "click-workers")
    assert pending_after["pending"] == 0

    real_db.expire_all()
    row = real_db.query(URLMapping).filter_by(short_code="recov-1").first()
    assert row.click_count == 1