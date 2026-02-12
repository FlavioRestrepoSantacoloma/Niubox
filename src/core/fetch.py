"""HTTP fetching with retries, rate-limiting, and stable headers."""
from __future__ import annotations

import hashlib
import logging
import time
from threading import Lock
from urllib.parse import urlparse

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from src.core.config import settings

logger = logging.getLogger(__name__)

_domain_locks: dict[str, float] = {}
_global_lock = Lock()


def _rate_limit(domain: str) -> None:
    """Enforce minimum interval between requests to the same domain."""
    interval = settings.crawling.min_request_interval
    with _global_lock:
        last = _domain_locks.get(domain, 0)
        elapsed = time.time() - last
        if elapsed < interval:
            time.sleep(interval - elapsed)
        _domain_locks[domain] = time.time()


def _default_headers() -> dict[str, str]:
    return {
        "User-Agent": settings.crawling.user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-CO,es;q=0.9,en;q=0.8",
    }


@retry(
    stop=stop_after_attempt(settings.crawling.retry_attempts),
    wait=wait_exponential(multiplier=settings.crawling.retry_backoff, min=1, max=30),
    reraise=True,
)
def fetch_url(url: str, timeout: int | None = None, allow_redirects: bool = True) -> requests.Response:
    """Fetch a URL with retries, rate-limiting, and timeout."""
    domain = urlparse(url).netloc
    _rate_limit(domain)
    timeout = timeout or settings.crawling.request_timeout
    logger.debug("Fetching %s", url)
    resp = requests.get(url, headers=_default_headers(), timeout=timeout, allow_redirects=allow_redirects)
    resp.raise_for_status()
    return resp


def fetch_pdf(url: str, timeout: int | None = None) -> bytes:
    """Fetch PDF content as bytes."""
    resp = fetch_url(url, timeout=timeout)
    return resp.content


def url_hash(url: str) -> str:
    """SHA-256 hash of a URL string."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def canonicalize_url(url: str) -> str:
    """Normalize a URL for deduplication: strip tracking params, fragments, trailing slashes."""
    from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

    STRIP_PARAMS = {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "fbclid", "gclid", "msclkid", "ref", "source", "sref",
        "_ga", "_gl", "mc_cid", "mc_eid",
    }

    parsed = urlparse(url)
    # Strip fragment
    # Clean query params
    qs = parse_qs(parsed.query, keep_blank_values=False)
    cleaned = {k: v for k, v in qs.items() if k.lower() not in STRIP_PARAMS}
    new_query = urlencode(cleaned, doseq=True)
    # Normalize path: strip trailing slash (except root)
    path = parsed.path.rstrip("/") or "/"
    # Lowercase scheme and host
    canonical = urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        path,
        parsed.params,
        new_query,
        "",  # no fragment
    ))
    return canonical
