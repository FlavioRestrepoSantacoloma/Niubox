"""Gmail API client for reading Google Alerts from niuboxalerts@gmail.com."""
from __future__ import annotations

import base64
import logging
import re
from datetime import datetime

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from src.core.config import settings

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def _get_credentials() -> Credentials:
    """Build OAuth2 credentials from stored refresh token."""
    creds = Credentials(
        token=None,
        refresh_token=settings.gmail.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.gmail.oauth_client_id,
        client_secret=settings.gmail.oauth_client_secret,
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return creds


def _get_service():
    creds = _get_credentials()
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def fetch_alert_messages(since_internal_date: int | None = None) -> list[dict]:
    """Fetch Google Alert messages from Gmail.

    Args:
        since_internal_date: Unix timestamp (ms) of last processed message.
            If provided, only messages newer than this are returned.

    Returns:
        List of dicts: {message_id, internal_date, subject, urls}
    """
    service = _get_service()
    query = settings.gmail.inbox_query
    if since_internal_date:
        # Gmail API doesn't support internalDate in query, so we filter after fetch
        pass

    results: list[dict] = []
    page_token = None

    while True:
        resp = (
            service.users()
            .messages()
            .list(userId="me", q=query, pageToken=page_token, maxResults=100)
            .execute()
        )
        messages = resp.get("messages", [])
        if not messages:
            break

        for msg_stub in messages:
            msg = (
                service.users()
                .messages()
                .get(userId="me", id=msg_stub["id"], format="full")
                .execute()
            )
            internal_date = int(msg.get("internalDate", 0))

            # Skip already-processed messages
            if since_internal_date and internal_date <= since_internal_date:
                continue

            # Extract subject
            headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
            subject = headers.get("Subject", "")

            # Extract body HTML
            body_html = _extract_body(msg.get("payload", {}))
            urls = _extract_urls_from_alert(body_html) if body_html else []

            results.append({
                "message_id": msg_stub["id"],
                "internal_date": internal_date,
                "subject": subject,
                "urls": urls,
            })

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    logger.info("Fetched %d alert messages from Gmail", len(results))
    return results


def _extract_body(payload: dict) -> str | None:
    """Recursively extract HTML body from Gmail message payload."""
    mime_type = payload.get("mimeType", "")
    if mime_type == "text/html":
        data = payload.get("body", {}).get("data", "")
        if data:
            return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

    parts = payload.get("parts", [])
    for part in parts:
        result = _extract_body(part)
        if result:
            return result
    return None


def _extract_urls_from_alert(html: str) -> list[str]:
    """Extract article URLs from a Google Alert email HTML body.

    Google Alerts emails contain links to google.com/url?... redirects.
    We extract the actual target URL from the 'url' parameter.
    """
    from urllib.parse import parse_qs, urlparse

    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    urls: list[str] = []
    seen: set[str] = set()

    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        # Google redirect URLs
        if "google.com/url" in href:
            parsed = urlparse(href)
            qs = parse_qs(parsed.query)
            target = qs.get("url", qs.get("q", [None]))[0]
            if target and target not in seen:
                seen.add(target)
                urls.append(target)
        elif href.startswith("http") and "google.com" not in href:
            if href not in seen:
                seen.add(href)
                urls.append(href)

    return urls
