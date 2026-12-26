"""Best-effort search-engine notifications (Google Indexing API + IndexNow) on new job insert."""

import base64
import json
import logging
import os
import time
from typing import Optional

import requests

logger = logging.getLogger(__name__)

SITE_BASE_URL = (os.getenv("SITE_BASE_URL") or "https://freegovtjob.info").rstrip("/")
INDEXNOW_KEY = (os.getenv("INDEXNOW_KEY") or "freegovtjob2026indexnow8a4c9e1b").strip()
INDEXNOW_ENDPOINT = "https://api.indexnow.org/indexnow"
GOOGLE_INDEXING_URL = "https://indexing.googleapis.com/v3/urlNotifications:publish"
GOOGLE_INDEXING_SCOPE = "https://www.googleapis.com/auth/indexing"

_cached_google_token: Optional[str] = None
_cached_google_token_exp: float = 0.0


def _normalise_private_key(key: str) -> str:
    key = key.strip()
    if key.startswith('"') and key.endswith('"'):
        key = key[1:-1]
    return key.replace("\\n", "\n").replace("\r\n", "\n").replace("\r", "\n")


def _get_google_token() -> Optional[str]:
    global _cached_google_token, _cached_google_token_exp
    now = time.time()
    if _cached_google_token and now < _cached_google_token_exp:
        return _cached_google_token

    try:
        import google.auth.transport.requests as google_requests
        import google.oauth2.service_account as service_account
    except ImportError:
        return None

    info = None
    raw_json = (os.getenv("GOOGLE_INDEXING_CREDENTIALS") or "").strip()
    if raw_json:
        for decoder in (
            lambda s: json.loads(s),
            lambda s: json.loads(base64.b64decode(s).decode("utf-8")),
        ):
            try:
                info = decoder(raw_json)
                break
            except Exception:
                continue
    elif os.getenv("GOOGLE_CLIENT_EMAIL") and os.getenv("GOOGLE_PRIVATE_KEY"):
        info = {
            "type": "service_account",
            "client_email": os.getenv("GOOGLE_CLIENT_EMAIL", "").strip(),
            "private_key": _normalise_private_key(os.getenv("GOOGLE_PRIVATE_KEY", "")),
            "token_uri": "https://oauth2.googleapis.com/token",
        }

    if not info:
        return None

    if "private_key" in info:
        info["private_key"] = _normalise_private_key(info["private_key"])

    try:
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=[GOOGLE_INDEXING_SCOPE]
        )
        creds.refresh(google_requests.Request())
        _cached_google_token = creds.token
        _cached_google_token_exp = now + 3000
        return _cached_google_token
    except Exception as exc:
        logger.debug(f"Google Indexing auth unavailable: {exc}")
        return None


def ping_google_indexing(url: str, action: str = "URL_UPDATED") -> bool:
    """Notify Google Indexing API for a single JobPosting URL. Non-fatal if unconfigured."""
    token = _get_google_token()
    if not token:
        return False

    try:
        resp = requests.post(
            GOOGLE_INDEXING_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={"url": url, "type": action},
            timeout=10,
        )
        if resp.status_code == 200:
            logger.info(f"  -> Google Indexing API ({action}): {url}")
            return True
        logger.warning(f"  -> Google Indexing API HTTP {resp.status_code}: {resp.text[:150]}")
        return False
    except Exception as exc:
        logger.warning(f"  -> Google Indexing API error: {exc}")
        return False


def ping_indexnow(urls: list[str]) -> bool:
    """Notify IndexNow (Bing, DuckDuckGo, Yandex, Seznam) for newly published URLs."""
    if not INDEXNOW_KEY or not urls:
        return False

    host = SITE_BASE_URL.replace("https://", "").replace("http://", "").split("/")[0]
    payload = {
        "host": host,
        "key": INDEXNOW_KEY,
        "keyLocation": f"{SITE_BASE_URL}/{INDEXNOW_KEY}.txt",
        "urlList": urls,
    }
    try:
        resp = requests.post(INDEXNOW_ENDPOINT, json=payload, timeout=10)
        if resp.status_code in (200, 202):
            logger.info(f"  -> IndexNow notified ({len(urls)} URL(s))")
            return True
        logger.debug(f"  -> IndexNow HTTP {resp.status_code}: {resp.text[:120]}")
        return False
    except Exception as exc:
        logger.debug(f"  -> IndexNow ping skipped: {exc}")
        return False


def notify_new_job(slug_or_id: str) -> bool:
    """Ping Google Indexing API and IndexNow right after inserting a job. Returns True if Google accepted it."""
    if not slug_or_id:
        return False
    job_url = f"{SITE_BASE_URL}/jobs/{slug_or_id}"
    google_ok = ping_google_indexing(job_url, "URL_UPDATED")
    ping_indexnow([job_url, f"{SITE_BASE_URL}/", f"{SITE_BASE_URL}/jobs"])
    return google_ok
