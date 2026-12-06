import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

import main
import app.api.routes_urls
import app.api.routes_health
import app.api.routes_analytics
import app.worker.click_worker
from database import Base, get_db
from models import URLMapping, APIKey
from app.security.auth import _hash


@pytest.fixture(autouse=True)
def disable_rate_limiting():
    """Disable rate limiting completely for all tests to prevent 429 errors."""
    app.api.routes_urls.limiter.enabled = False
    main.limiter.enabled = False
    yield
    app.api.routes_urls.limiter.enabled = True
    main.limiter.enabled = True


class FakeRedis:
    """In-memory stub for redis_client supporting Streams."""

    def __init__(self, preload=None):
        self.store = dict(preload or {})
        self.set_calls = []
        self.streams = {}
        self.msg_id_counter = 0

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, ex=None):
        self.store[key] = value
        self.set_calls.append((key, value, ex))

    def xadd(self, key, fields, maxlen=None, approximate=None):
        self.msg_id_counter += 1
        msg_id = f"{self.msg_id_counter}-0"
        if key not in self.streams:
            self.streams[key] = []
        self.streams[key].append((msg_id, fields))
        return msg_id

    def xrange(self, key, start, end, count=None):
        return self.streams.get(key, [])

    def xlen(self, key):
        return len(self.streams.get(key, []))

    def xgroup_create(self, key, groupname, id="0", mkstream=False):
        return True

    def xack(self, key, groupname, *ids):
        return 1

    def xreadgroup(self, groupname, consumername, streams, count=100, block=1000):
        key = list(streams.keys())[0]
        items = self.streams.get(key, [])
        if not items:
            return None
        res = [(key, list(items))]
        self.streams[key] = []  # clear after read
        return res

    def xautoclaim(self, key, groupname, consumername, min_idle_time, start_id="0-0", count=100):
        return ["0-0", [], []]

    def ping(self):
        return True


@pytest.fixture
def test_database(tmp_path):
    """Create an isolated SQLite database for one test."""
    database_url = f"sqlite:///{tmp_path / 'test.db'}"
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False},
    )
    session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    original_engine = main.engine
    main.engine = engine
    main.app.dependency_overrides[get_db] = override_get_db
    try:
        yield session_local
    finally:
        main.app.dependency_overrides.clear()
        main.engine = original_engine
        engine.dispose()


@pytest.fixture
def fake_redis(monkeypatch):
    """Replace redis_client with an in-memory stub for every test."""
    stub = FakeRedis()
    monkeypatch.setattr(app.api.routes_urls, "redis_client", stub)
    monkeypatch.setattr(app.api.routes_health, "redis_client", stub)
    monkeypatch.setattr(app.api.routes_analytics, "redis_client", stub)
    monkeypatch.setattr(app.worker.click_worker, "redis_client", stub)
    return stub


@pytest.fixture
def api_key_headers(test_database):
    """Create an API key for User A and return the headers."""
    raw_key = "test_key_user_a"
    db = test_database()
    db.add(APIKey(key_hash=_hash(raw_key), owner_id="owner_a"))
    db.commit()
    db.close()
    return {"X-API-Key": raw_key}


@pytest.fixture
def api_key_headers_b(test_database):
    """Create an API key for User B and return the headers."""
    raw_key = "test_key_user_b"
    db = test_database()
    db.add(APIKey(key_hash=_hash(raw_key), owner_id="owner_b"))
    db.commit()
    db.close()
    return {"X-API-Key": raw_key}


@pytest.fixture
def client(test_database, fake_redis):
    """Provide a TestClient backed by the isolated test database and fake cache."""
    with TestClient(main.app) as test_client:
        yield test_client


# ---------- POST /shorten ----------

def test_shorten_valid_url(client, api_key_headers):
    response = client.post("/shorten", json={"original_url": "https://example.com"}, headers=api_key_headers)
    assert response.status_code == 200
    payload = response.json()
    assert "short_code" in payload
    assert "short_url" in payload
    assert payload["original_url"] == "https://example.com"


def test_shorten_idempotent(client, api_key_headers):
    url = "https://example.com"
    first_response = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
    second_response = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert first_response.json()["short_code"] == second_response.json()["short_code"]


def test_shorten_requires_api_key(client):
    """No API key should return 401 Unauthorized."""
    response = client.post("/shorten", json={"original_url": "https://example.com"})
    assert response.status_code == 401


def test_shorten_invalid_url(client, api_key_headers):
    response = client.post("/shorten", json={"original_url": "notaurl"}, headers=api_key_headers)
    assert response.status_code == 422


def test_shorten_rejects_url_without_host(client, api_key_headers):
    response = client.post("/shorten", json={"original_url": "https://"}, headers=api_key_headers)
    assert response.status_code == 422


def test_shorten_rejects_url_with_whitespace(client, api_key_headers):
    response = client.post("/shorten", json={"original_url": "https://exa mple.com"}, headers=api_key_headers)
    assert response.status_code == 422


def test_shorten_rejects_url_without_dot_in_host(client, api_key_headers):
    response = client.post("/shorten", json={"original_url": "https://notadomain"}, headers=api_key_headers)
    assert response.status_code == 422


def test_shorten_rejects_localhost(client, api_key_headers):
    """Internal/loopback destinations are rejected per security requirements."""
    response = client.post(
        "/shorten",
        json={"original_url": "http://localhost:8080/app"},
        headers=api_key_headers,
    )
    assert response.status_code == 400
    detail = response.json()["detail"].lower()
    assert "localhost" in detail or "private" in detail or "loopback" in detail


def test_shorten_accepts_url_with_port_and_path(client, api_key_headers):
    url = "https://example.com:8443/a/b?x=1&y=2#frag"
    response = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
    assert response.status_code == 200
    assert response.json()["original_url"] == url


def test_shorten_trims_leading_trailing_whitespace(client, api_key_headers):
    response = client.post(
        "/shorten", json={"original_url": "  https://example.com  "}, headers=api_key_headers
    )
    assert response.status_code == 200
    assert response.json()["original_url"] == "https://example.com"


# ---------- GET /{short_code} (Public) ----------

def test_redirect_valid_code(client, api_key_headers):
    url = "https://example.com"
    shorten_response = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
    short_code = shorten_response.json()["short_code"]
    response = client.get(f"/{short_code}", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == url


def test_redirect_cache_hit_uses_cached_url_and_increments_clicks(
    test_database, monkeypatch, api_key_headers
):
    """Cache hit returns the cached URL without querying Redis.set again."""
    preloaded = FakeRedis(preload={"url:cached-code": "https://cached.example.com"})
    monkeypatch.setattr(app.api.routes_urls, "redis_client", preloaded)
    monkeypatch.setattr(app.api.routes_analytics, "redis_client", preloaded)
    # Also patch the worker's redis client so the drain below reads the same stream.
    monkeypatch.setattr(app.worker.click_worker, "redis_client", preloaded)

    with TestClient(main.app) as client:
        response = client.post(
            "/shorten", json={"original_url": "https://example.com"}, headers=api_key_headers
        )
        short_code = response.json()["short_code"]
        preloaded.store[f"url:{short_code}"] = "https://cached.example.com"

        redirect_response = client.get(f"/{short_code}", follow_redirects=False)
        assert redirect_response.status_code == 307
        assert redirect_response.headers["location"] == "https://cached.example.com"

        # Simulate the background worker draining the click stream into the DB.
        from app.worker.click_worker import ClickFlushWorker
        ClickFlushWorker(session_factory=test_database).run_once()

        analytics_response = client.get(f"/analytics/{short_code}", headers=api_key_headers)

    assert analytics_response.json()["click_count"] == 1
    assert preloaded.set_calls == []


def test_redirect_cache_miss_populates_cache(client, fake_redis, api_key_headers):
    """First lookup populates the cache; second lookup uses it."""
    url = "https://example.com"
    shorten_response = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
    short_code = shorten_response.json()["short_code"]

    assert fake_redis.get(f"url:{short_code}") is None
    first = client.get(f"/{short_code}", follow_redirects=False)
    assert first.status_code == 307
    assert fake_redis.get(f"url:{short_code}") == url
    assert len(fake_redis.set_calls) == 1

    second = client.get(f"/{short_code}", follow_redirects=False)
    assert second.status_code == 307
    assert len(fake_redis.set_calls) == 1


def test_redirect_fails_open_when_redis_is_down(client, monkeypatch, api_key_headers):
    """If Redis raises on get(), the DB path still serves the redirect."""
    class BrokenRedis:
        def get(self, key): raise ConnectionError("Redis is down")
        def set(self, *args, **kwargs): raise ConnectionError("Redis is down")
        def xadd(self, *args, **kwargs): raise ConnectionError("Redis is down")
        def xreadgroup(self, *args, **kwargs): raise ConnectionError("Redis is down")
        def xack(self, *args, **kwargs): raise ConnectionError("Redis is down")
        def xlen(self, *args, **kwargs): raise ConnectionError("Redis is down")
        def xrange(self, *args, **kwargs): raise ConnectionError("Redis is down")
        def ping(self, *args, **kwargs): raise ConnectionError("Redis is down")

    broken = BrokenRedis()
    monkeypatch.setattr(app.api.routes_urls, "redis_client", broken)
    monkeypatch.setattr(app.api.routes_analytics, "redis_client", broken)
    monkeypatch.setattr(app.api.routes_health, "redis_client", broken)
    monkeypatch.setattr(app.worker.click_worker, "redis_client", broken)

    url = "https://example.com"
    shorten_response = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
    short_code = shorten_response.json()["short_code"]
    response = client.get(f"/{short_code}", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == url


def test_redirect_invalid_code(client):
    response = client.get("/nonexistent")
    assert response.status_code == 404


# ---------- GET /analytics/{short_code} ----------

def test_analytics_increments(client, test_database, api_key_headers):
    shorten_response = client.post(
        "/shorten", json={"original_url": "https://example.com"}, headers=api_key_headers
    )
    short_code = shorten_response.json()["short_code"]
    redirect_response = client.get(f"/{short_code}", follow_redirects=False)
    assert redirect_response.status_code == 307

    # Simulate the background worker draining the click stream into the DB.
    from app.worker.click_worker import ClickFlushWorker
    ClickFlushWorker(session_factory=test_database).run_once()

    analytics_response = client.get(f"/analytics/{short_code}", headers=api_key_headers)
    assert analytics_response.status_code == 200
    assert analytics_response.json()["click_count"] == 1


def test_analytics_requires_api_key(client, api_key_headers):
    shorten_response = client.post(
        "/shorten", json={"original_url": "https://example.com"}, headers=api_key_headers
    )
    short_code = shorten_response.json()["short_code"]
    response = client.get(f"/analytics/{short_code}")
    assert response.status_code == 401


def test_analytics_owner_scoped(client, api_key_headers, api_key_headers_b):
    """User B should not be able to view User A's analytics (returns 404)."""
    shorten_response = client.post(
        "/shorten", json={"original_url": "https://example.com"}, headers=api_key_headers
    )
    short_code = shorten_response.json()["short_code"]
    response_b = client.get(f"/analytics/{short_code}", headers=api_key_headers_b)
    assert response_b.status_code == 404


def test_analytics_invalid_code(client, api_key_headers):
    response = client.get("/analytics/nonexistent", headers=api_key_headers)
    assert response.status_code == 404


# ---------- Concurrency ----------

def test_concurrent_clicks_are_counted_correctly(client, test_database, api_key_headers):
    """Fire 20 redirects in parallel; final count after flush is exactly 20."""
    import concurrent.futures
    from app.worker.click_worker import ClickFlushWorker

    url = "https://example.com/concurrent"
    shorten_response = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
    short_code = shorten_response.json()["short_code"]

    def hit():
        return client.get(f"/{short_code}", follow_redirects=False).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda _: hit(), range(20)))

    assert all(code == 307 for code in results), f"Not all 307: {results}"
    worker = ClickFlushWorker(session_factory=test_database)
    worker._flush_once()

    analytics = client.get(f"/analytics/{short_code}", headers=api_key_headers).json()
    assert analytics["click_count"] == 20, f"Expected 20, got {analytics['click_count']}"


def test_simultaneous_duplicate_creation_returns_same_code(client, test_database, api_key_headers):
    """Fire 10 concurrent POST /shorten for the SAME URL."""
    import concurrent.futures

    url = "https://example.com/duplicate-race"
    codes = []

    def create():
        r = client.post("/shorten", json={"original_url": url}, headers=api_key_headers)
        if r.status_code == 200:
            codes.append(r.json()["short_code"])
        return r.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(lambda _: create(), range(10)))

    assert all(s == 200 for s in statuses), f"Not all 200: {statuses}"
    assert len(set(codes)) == 1, f"Expected one code, got {set(codes)}"

    db = test_database()
    try:
        count = (
            db.query(func.count(URLMapping.id))
            .filter(URLMapping.original_url == url)
            .scalar()
        )
        assert count == 1, f"Expected 1 row, found {count}"
    finally:
        db.close()


def test_short_code_collision_retries_and_succeeds(client, monkeypatch, api_key_headers):
    """Force a first-attempt collision; the retry loop must succeed."""
    import secrets as _secrets

    first = client.post(
        "/shorten", json={"original_url": "https://example.com/seed"}, headers=api_key_headers
    ).json()
    taken_code = first["short_code"]

    original_choice = _secrets.choice
    call_log = {"count": 0}

    def patched_choice(alphabet):
        call_log["count"] += 1
        if call_log["count"] <= 6:
            idx = call_log["count"] - 1
            return taken_code[idx]
        return original_choice(alphabet)

    monkeypatch.setattr(_secrets, "choice", patched_choice)

    response = client.post(
        "/shorten", json={"original_url": "https://example.com/collision-test"}, headers=api_key_headers
    )
    assert response.status_code == 200, f"Expected 200, got {response.status_code}"
    new_code = response.json()["short_code"]
    assert new_code != taken_code, "Retry should have produced a different code"


# ---------- Rate limiting ----------

def test_rate_limit_returns_429_after_quota(client, api_key_headers):
    """20 requests allowed per minute; the 21st returns 429."""
    app.api.routes_urls.limiter.enabled = True
    app.api.routes_urls.limiter.reset()

    url_base = "https://example.com/rate-limit-test-"
    statuses = []
    for i in range(25):
        r = client.post("/shorten", json={"original_url": f"{url_base}{i}"}, headers=api_key_headers)
        statuses.append(r.status_code)

    assert 429 in statuses, f"Expected a 429, got {statuses}"
    assert statuses.count(200) <= 20


# ---------- Health / Metrics ----------

def test_health_ready_metrics_are_reachable(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/metrics").status_code == 200
    body = client.get("/metrics").text
    assert "shortener_urls_total" in body
    assert "shortener_redis_up" in body


def test_metrics_reflect_test_database(client, api_key_headers):
    client.post("/shorten", json={"original_url": "https://metrics-test.example.com"}, headers=api_key_headers)
    body = client.get("/metrics").text
    assert "shortener_urls_total 1" in body, f"Unexpected metrics body:\n{body}"


def test_ready_reports_db_and_redis(client):
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["db"] is True, f"Expected db=True, got {body}"
    assert body["redis"] is True, f"Expected redis=True, got {body}"