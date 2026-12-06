import concurrent.futures
import logging

logger = logging.getLogger("url_shortener")

_redis_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)


def _redis_call_with_timeout(func, *args, timeout: float = 1.0, **kwargs):
    """Run a Redis command in a worker thread with a hard timeout.

    Returns the result on success, or None on timeout/exception. Failures are
    logged with the call name and exception type so that callers taking a
    fallback path leave an observable error trail instead of failing silently.
    """
    name = getattr(func, "__name__", repr(func))
    try:
        future = _redis_pool.submit(func, *args, **kwargs)
        return future.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        logger.warning(f"redis call_timeout fn={name} timeout={timeout}")
        return None
    except Exception as exc:
        logger.warning(f"redis call_failed fn={name} type={type(exc).__name__}")
        return None