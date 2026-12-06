import logging
import os
import socket
import time
import threading
from redis.exceptions import RedisError

from app.db.session import redis_client
from app.repositories.click_event_repo import increment_click_idempotent

logger = logging.getLogger("url_shortener")

STREAM_KEY = "clicks:stream"
GROUP_NAME = "click-workers"
# Each instance/pod must have a unique consumer name so Redis Streams can
# distribute messages across consumers. gethostname() gives: container ID
# (Docker), pod name (K8s), or machine name (local) — all unique per instance.
CONSUMER_NAME = os.getenv("WORKER_CONSUMER_NAME", socket.gethostname())


class ClickFlushWorker:
    """Worker that reads from a Redis Stream, applies idempotent DB updates, and ACKs."""

    def __init__(self, interval: float = 1.0, claim_idle_ms: int = 30_000, session_factory=None):
        self.interval = interval
        self.claim_idle_ms = claim_idle_ms
        self._stop = False
        self._thread = None
        if session_factory is None:
            from database import SessionLocal
            session_factory = SessionLocal
        self._session_factory = session_factory
        self._group_ready = False

    def start(self) -> None:
        def run():
            while not self._stop:
                try:
                    self.run_once()
                except Exception as exc:
                    logger.error(f"worker tick_failed type={type(exc).__name__}")
                time.sleep(self.interval)
        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop = True
        if self._thread:
            self._thread.join(timeout=2.0)

    def _ensure_group(self) -> None:
        if self._group_ready:
            return
        try:
            redis_client.xgroup_create(STREAM_KEY, GROUP_NAME, id="0", mkstream=True)
        except RedisError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        self._group_ready = True

    def _process_one(self, msg_id: str, fields: dict) -> bool:
        """Apply one click. Acknowledge ONLY after DB commit."""
        if isinstance(msg_id, bytes):
            msg_id = msg_id.decode("utf-8")

        code = None
        if isinstance(fields, dict):
            code = fields.get(b"code") or fields.get("code")
            if isinstance(code, bytes):
                code = code.decode("utf-8")

        if not code:
            redis_client.xack(STREAM_KEY, GROUP_NAME, msg_id)
            return True

        try:
            db = self._session_factory()
            increment_click_idempotent(db, msg_id, code)
            db.commit()
            db.close()
        except Exception as exc:
            logger.error(f"worker write_failed msg_id={msg_id} err={type(exc).__name__}")
            return False  # DO NOT ACK — let another worker pick it up after timeout.

        redis_client.xack(STREAM_KEY, GROUP_NAME, msg_id)
        return True

    def run_once(self) -> None:
        self._ensure_group()

        try:
            claimed = redis_client.xautoclaim(
                STREAM_KEY, GROUP_NAME, CONSUMER_NAME,
                min_idle_time=self.claim_idle_ms, start_id="0-0", count=100,
            )
            _, claimed_msgs, _ = claimed
            for msg_id, fields in claimed_msgs:
                self._process_one(msg_id, fields)
        except RedisError as exc:
            logger.error(f"worker xautoclaim_failed err={type(exc).__name__}")

        try:
            resp = redis_client.xreadgroup(
                GROUP_NAME, CONSUMER_NAME, {STREAM_KEY: ">"}, count=100, block=1000
            )
            for _stream, items in resp or []:
                for msg_id, fields in items:
                    self._process_one(msg_id, fields)
        except RedisError as exc:
            logger.error(f"worker xreadgroup_failed err={type(exc).__name__}")

    def _flush_once(self):
        self.run_once()