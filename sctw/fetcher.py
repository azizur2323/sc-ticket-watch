"""HTTP layer: polite, robots.txt-aware, and honest about being blocked.

This module NEVER tries to defeat CAPTCHAs, bot protection or access restrictions.
If the site refuses automated access, the result is reported as 'blocked' and the
engine backs off and tells the user.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple
from urllib import robotparser
from urllib.parse import urlparse

import requests

from .settings import Settings

HTML_ACCEPT = "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"
JSON_ACCEPT = "application/json,text/plain;q=0.8,*/*;q=0.5"
MAX_BYTES = 6 * 1024 * 1024
ROBOTS_TTL = 6 * 3600

_BLOCK_MARKERS = (
    "cf-chl", "just a moment", "attention required", "captcha", "cf-browser-verification",
    "access denied", "request blocked", "incapsula", "px-captcha", "are you a robot",
    "unusual traffic", "bot detection", "verify you are human", "ddos protection",
)


@dataclass
class FetchResult:
    url: str
    final_url: str = ""
    ok: bool = False
    status: int = 0
    text: str = ""
    content_type: str = ""
    error_kind: str = ""     # timeout | connection | ssl | http | blocked | rate_limited | robots | error
    error: str = ""
    elapsed_ms: int = 0
    not_modified: bool = False
    retry_after: int = 0


def looks_blocked(status: int, text: str) -> bool:
    """True if the response is an anti-bot / access-denied page rather than real content."""
    low = (text or "")[:30000].lower()
    has_marker = any(m in low for m in _BLOCK_MARKERS)
    if status in (401, 403):
        return True
    if status in (429, 503) and (has_marker or status == 429):
        return True
    if status == 200 and has_marker:
        # real pages that merely mention "captcha" in a form are long; challenge pages are tiny
        visible = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", low, flags=re.S)
        if len(visible.split()) < 120 or "just a moment" in low[:2000] or "cf-chl" in low:
            return True
    return False


def _parse_retry_after(value: Optional[str]) -> int:
    if not value:
        return 0
    try:
        return max(0, min(int(float(value)), 3600))
    except ValueError:
        return 0


class Fetcher:
    def __init__(self, settings_getter: Callable[[], Settings]):
        self._settings = settings_getter
        self._session = requests.Session()
        self._lock = threading.Lock()
        self._robots: Dict[str, Tuple[Optional[robotparser.RobotFileParser], float]] = {}
        self._cache: Dict[str, Tuple[str, str, str]] = {}   # url -> (etag, last_modified, text)
        self.requests_made = 0

    # ------------------------------------------------------------------
    def _headers(self, accept: str) -> dict:
        s = self._settings()
        return {"User-Agent": s.user_agent, "Accept": accept,
                "Accept-Language": "en-US,en;q=0.8,bn;q=0.6", "Connection": "keep-alive"}

    def robots_allows(self, url: str) -> Tuple[bool, str]:
        s = self._settings()
        if not s.respect_robots:
            return True, ""
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        now = time.time()
        with self._lock:
            entry = self._robots.get(origin)
        if entry is None or now - entry[1] > ROBOTS_TTL:
            rp: Optional[robotparser.RobotFileParser] = entry[0] if entry else None
            try:
                r = self._session.get(origin + "/robots.txt", headers=self._headers("text/plain"),
                                      timeout=s.request_timeout)
                if r.status_code == 200:
                    rp = robotparser.RobotFileParser()
                    rp.parse(r.text.splitlines())
                elif 400 <= r.status_code < 500:
                    rp = None            # no robots.txt => everything allowed
                # 5xx: keep previous copy if we have one, otherwise allow (and retry later)
            except requests.RequestException:
                pass                       # network trouble: the real request will report it
            with self._lock:
                self._robots[origin] = (rp, now)
            entry = (rp, now)
        rp = entry[0]
        if rp is None:
            return True, ""
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        if rp.can_fetch("SCTicketWatch", origin + path) and rp.can_fetch(s.user_agent, origin + path):
            return True, ""
        return False, f"robots.txt on {parts.netloc} disallows {path}"

    # ------------------------------------------------------------------
    def get(self, url: str, accept: str = HTML_ACCEPT, use_cache: bool = True) -> FetchResult:
        s = self._settings()
        res = FetchResult(url=url)
        allowed, why = self.robots_allows(url)
        if not allowed:
            res.error_kind, res.error = "robots", why
            return res
        headers = self._headers(accept)
        cached = self._cache.get(url) if use_cache else None
        if cached:
            if cached[0]:
                headers["If-None-Match"] = cached[0]
            if cached[1]:
                headers["If-Modified-Since"] = cached[1]
        t0 = time.monotonic()
        try:
            self.requests_made += 1
            r = self._session.get(url, headers=headers, timeout=s.request_timeout,
                                  stream=True, allow_redirects=True)
            body = bytearray()
            for chunk in r.iter_content(65536):
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    break
            r.close()
            res.elapsed_ms = int((time.monotonic() - t0) * 1000)
            res.status = r.status_code
            res.final_url = r.url
            res.content_type = r.headers.get("Content-Type", "")
            res.retry_after = _parse_retry_after(r.headers.get("Retry-After"))
            enc = "utf-8"
            m = re.search(r"charset=([\w\-]+)", res.content_type, re.I)
            if m:
                enc = m.group(1)
            try:
                text = bytes(body).decode(enc, "replace")
            except LookupError:
                text = bytes(body).decode("utf-8", "replace")
            if r.status_code == 304 and cached:
                res.ok, res.not_modified, res.text = True, True, cached[2]
                return res
            res.text = text
            if looks_blocked(r.status_code, text):
                res.error_kind = "rate_limited" if r.status_code == 429 else "blocked"
                res.error = (f"The site refused or challenged the automated request (HTTP {r.status_code}). "
                             "SC Ticket Watch does not bypass bot protection.")
                return res
            if r.status_code >= 400:
                res.error_kind = "http"
                res.error = f"HTTP {r.status_code}"
                return res
            res.ok = True
            if use_cache:
                self._cache[url] = (r.headers.get("ETag", ""), r.headers.get("Last-Modified", ""), text)
            return res
        except requests.exceptions.Timeout:
            res.error_kind, res.error = "timeout", f"Timed out after {s.request_timeout}s"
        except requests.exceptions.SSLError as exc:
            res.error_kind, res.error = "ssl", f"SSL problem: {exc}"
        except requests.exceptions.ConnectionError as exc:
            res.error_kind, res.error = "connection", f"Cannot reach the website ({_short(exc)})"
        except requests.exceptions.RequestException as exc:
            res.error_kind, res.error = "error", _short(exc)
        res.elapsed_ms = int((time.monotonic() - t0) * 1000)
        return res

    def close(self) -> None:
        self._session.close()


def _short(exc: Exception) -> str:
    s = str(exc)
    return (s[:160] + "...") if len(s) > 160 else s
