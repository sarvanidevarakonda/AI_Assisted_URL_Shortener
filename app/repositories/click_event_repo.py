from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from app.db.models import ClickEvent, URLMapping


def _insert_ignore(session, msg_id: str, short_code: str):
    values = {"msg_id": msg_id, "short_code": short_code}
    if session.bind.dialect.name == "postgresql":
        return pg_insert(ClickEvent).values(**values).on_conflict_do_nothing(index_elements=["msg_id"])
    return sqlite_insert(ClickEvent).values(**values).on_conflict_do_nothing(index_elements=["msg_id"])


def increment_click_idempotent(session, msg_id: str, short_code: str) -> bool:
    """Increment click_count exactly once per msg_id. Returns True if applied."""
    res = session.execute(_insert_ignore(session, msg_id, short_code))
    if res.rowcount == 0:
        return False  # duplicate delivery — already applied
    session.execute(
        update(URLMapping)
        .where(URLMapping.short_code == short_code)
        .values(click_count=URLMapping.click_count + 1)
    )
    return True


def increment_click_direct(session, short_code: str) -> bool:
    """Non-idempotent direct increment, used as enqueue-failure fallback."""
    res = session.execute(
        update(URLMapping)
        .where(URLMapping.short_code == short_code)
        .values(click_count=URLMapping.click_count + 1)
    )
    return res.rowcount > 0