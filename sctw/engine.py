"""Monitoring engine (no GUI code - runs on its own thread, reports through callbacks)."""
from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
from urllib.parse import urlparse

from .database import Database
from .detector import Alert, AlertDecider, Verdict, diff_verdicts, evaluate
from .fetcher import JSON_ACCEPT, Fetcher, FetchResult
from .parser import PageAnalysis, TitleMatcher, analyze_html, analyze_json_text, same_site
from .settings import MIN_INTERVAL, Settings, SettingsManager

log = logging.getLogger(__name__)

MAX_SECTION_PAGES = 2
MAX_FOLLOW_PAGES = 3
MAX_API_PAGES = 2


# --------------------------------------------------------------------------- scheduling


def compute_delay(s: Settings, now: float, failures: int, error_kind: str = "",
                  retry_after: int = 0, jitter: float = 0.0) -> float:
    """Seconds until the next check. Pure function so it can be unit-tested."""
    base = float(s.interval_seconds)
    if s.adaptive_polling:
        opens = s.expected_open_epoch()
        if opens is not None:
            window = s.adaptive_window_hours * 3600
            if opens - window <= now <= opens + 2 * 3600:
                base = max(float(MIN_INTERVAL), min(base, float(s.fast_interval_seconds)))
    if failures > 0:
        n = min(failures, 8)
        if error_kind in ("connection", "ssl"):
            # offline: probe quickly so we resume as soon as the connection returns
            delay = min(15.0 * (2 ** (n - 1)), 90.0)
            delay = max(delay, 15.0)
        elif error_kind in ("blocked", "rate_limited"):
            delay = max(float(retry_after), min(600.0 * (2 ** (n - 1)), 3600.0))
        elif error_kind == "robots":
            delay = 3600.0
        else:
            delay = min(base * (2 ** (n - 1)), 900.0)
            delay = max(delay, base)
        return delay * (1.0 + jitter)
    return max(float(MIN_INTERVAL), base) * (1.0 + jitter)


# --------------------------------------------------------------------------- results


@dataclass
class CycleResult:
    ok: bool
    verdict: Optional[Verdict] = None
    error_kind: str = ""
    error: str = ""
    retry_after: int = 0
    requests: int = 0
    duration_ms: int = 0
    pages: List[dict] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class MonitorEngine:
    def __init__(self, settings: SettingsManager, db: Database, fetcher: Optional[Fetcher] = None,
                 on_event: Optional[Callable[[dict], None]] = None,
                 on_status: Optional[Callable[[dict], None]] = None,
                 on_alert: Optional[Callable[[Alert], None]] = None,
                 request_gap: float = 0.8):
        self.settings = settings
        self.db = db
        self.fetcher = fetcher or Fetcher(settings.get)
        self.on_event = on_event or (lambda e: None)
        self.on_status = on_status or (lambda s: None)
        self.on_alert = on_alert or (lambda a: None)
        self.request_gap = request_gap
        self.decider = AlertDecider(db, emit=lambda k, l, m: self._emit(k, l, m))

        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._paused = True
        self._want_run = False
        self._force = False
        self._next_due = 0.0                 # monotonic
        self._next_check_ts: Optional[float] = None
        self._last_check_ts: Optional[float] = None
        self.heartbeat = time.time()
        self._failures = 0
        self._last_error_kind = ""
        self._last_error_msg = ""
        self._last_retry_after = 0
        self._sections: List[str] = []
        self._api_dead: Dict[str, float] = {}
        self._page_state: Dict[str, dict] = {}
        self._cycle_no = 0
        self._state = "idle"
        self._last_verdict: Optional[Verdict] = Verdict.from_dict(db.kv_get("last_verdict"))
        if db.kv_get("last_verdict") is None:
            self._last_verdict = None
        self.last_result: Optional[CycleResult] = None
        self._checking = False

    # ------------------------------------------------------------------ control
    def start(self) -> None:
        with self._lock:
            self._want_run = True
            self._paused = False
            self._next_due = 0.0
            self._ensure_thread()
            self._set_state("monitoring")
        self._wake.set()
        self._emit("control", "info", "Monitoring started")

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            self._next_check_ts = None
            self._set_state("paused")
        self._wake.set()
        self._emit("control", "info", "Monitoring paused")

    def check_now(self) -> None:
        with self._lock:
            self._force = True
            self._want_run = True
            self._ensure_thread()
        self._wake.set()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout)

    def settings_changed(self) -> None:
        """Re-plan the next check using the (possibly new) interval."""
        with self._lock:
            if self._paused or self._last_check_ts is None:
                return
            s = self.settings.get()
            d = compute_delay(s, time.time(), self._failures, self._last_error_kind, self._last_retry_after)
            due = time.monotonic() + d
            self._next_due = min(self._next_due, due) if self._next_due else due
            self._next_check_ts = time.time() + max(0.0, self._next_due - time.monotonic())
        self._wake.set()
        self._publish()

    @property
    def is_paused(self) -> bool:
        return self._paused

    def thread_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def ensure_alive(self) -> bool:
        """Watchdog hook. Returns True if the worker had to be restarted."""
        if self._want_run and not self._stop.is_set() and not self.thread_alive():
            self._emit("watchdog", "error", "Monitoring thread stopped unexpectedly - restarting it")
            with self._lock:
                self._ensure_thread()
            return True
        if self._want_run and not self._paused and time.time() - self.heartbeat > 180:
            self._emit("watchdog", "error", "Monitoring appears stuck (no heartbeat for 3 minutes)")
            self.heartbeat = time.time()
        return False

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="sctw-monitor", daemon=True)
            self._thread.start()

    # ------------------------------------------------------------------ status / events
    def _set_state(self, st: str) -> None:
        self._state = st
        self._publish()

    def status(self) -> dict:
        totals = self.db.check_totals()
        v = self._last_verdict
        return {
            "state": self._state,
            "running": self._want_run and not self._paused,
            "paused": self._paused,
            "checking": self._checking,
            "last_check_ts": self._last_check_ts,
            "last_success_ts": self.db.last_success_ts(),
            "next_check_ts": self._next_check_ts,
            "success_count": totals["success"],
            "fail_count": totals["failed"],
            "consecutive_failures": self._failures,
            "last_error": self._last_error_msg,
            "error_kind": self._last_error_kind,
            "level": v.level if v else 0,
            "score": v.score if v else 0,
            "level_text": v.text if v else "Not checked yet",
            "best_url": v.best_url if v else "",
            "showtimes": v.showtimes if v else [],
            "thread_alive": self.thread_alive(),
        }

    def _publish(self) -> None:
        try:
            self.on_status(self.status())
        except Exception:
            log.exception("on_status callback failed")

    def _emit(self, kind: str, level: str, message: str, data: Optional[dict] = None) -> dict:
        ev = self.db.add_event(kind, level, message, data)
        try:
            self.on_event(ev)
        except Exception:
            log.exception("on_event callback failed")
        return ev

    # ------------------------------------------------------------------ main loop
    def _loop(self) -> None:
        log.info("monitor thread started")
        while not self._stop.is_set():
            self.heartbeat = time.time()
            try:
                now_m = time.monotonic()
                with self._lock:
                    force = self._force
                    due = (not self._paused) and now_m >= self._next_due
                if force or due:
                    with self._lock:
                        self._force = False
                    self._run_and_schedule()
            except Exception as exc:   # never let the loop die
                log.exception("monitor loop error")
                try:
                    self._emit("error", "error", f"Internal error: {exc!r}. Retrying shortly.")
                except Exception:
                    pass
                with self._lock:
                    self._next_due = time.monotonic() + 30
                    self._next_check_ts = time.time() + 30
            wait = 1.0
            self._wake.wait(timeout=wait)
            self._wake.clear()
        log.info("monitor thread stopped")

    def _run_and_schedule(self) -> None:
        s = self.settings.get()
        self._checking = True
        if self._state not in ("offline", "error", "blocked"):
            self._state = "monitoring" if not self._paused else "paused"
        self._publish()
        res = self.run_cycle()
        self._checking = False
        jitter = random.uniform(-0.08, 0.08)
        delay = compute_delay(s, time.time(), self._failures, self._last_error_kind,
                              self._last_retry_after, jitter)
        with self._lock:
            if not self._paused:
                self._next_due = time.monotonic() + delay
                self._next_check_ts = time.time() + delay
            else:
                self._next_check_ts = None
        self._publish()

    # ------------------------------------------------------------------ one check
    def _gap(self) -> None:
        if self.request_gap > 0:
            self._stop.wait(self.request_gap)

    def _fetch_page(self, url: str, matcher: TitleMatcher, res: CycleResult, trusted=False,
                    api=False) -> Optional[PageAnalysis]:
        fr: FetchResult = (self.fetcher.get(url, accept=JSON_ACCEPT) if api else self.fetcher.get(url))
        res.requests += 1
        res.pages.append({"url": url, "status": fr.status, "ok": fr.ok, "kind": fr.error_kind,
                          "ms": fr.elapsed_ms, "error": fr.error, "api": api, "trusted": trusted})
        if not fr.ok:
            return fr_to_failure(fr)
        if api:
            return analyze_json_text(fr.text, url, matcher)
        return analyze_html(fr.text, fr.final_url or url, matcher, trusted=trusted)

    def run_cycle(self) -> CycleResult:
        """One complete check. Safe to call directly (used by the tests)."""
        s = self.settings.get()
        t0 = time.monotonic()
        self._cycle_no += 1
        matcher = TitleMatcher(s.movie_title, s.title_aliases)
        res = CycleResult(ok=False)
        analyses: List[PageAnalysis] = []
        fetched: set = set()
        try:
            # ---- 1. primary pages ------------------------------------------------
            primary = [s.site_url] + list(s.extra_urls)
            home_failed: Optional[PageFailure] = None
            for i, url in enumerate(primary):
                fetched.add(url)
                out = self._fetch_page(url, matcher, res)
                if isinstance(out, PageFailure):
                    if i == 0:
                        home_failed = out
                        break
                    res.warnings.append(f"{url}: {out.error}")
                elif out is not None:
                    analyses.append(out)
                    self._note_page_change(out, res)
                if i < len(primary) - 1:
                    self._gap()
            if home_failed is not None:
                res.error_kind, res.error = home_failed.kind, home_failed.error
                res.retry_after = home_failed.retry_after
                return self._finish(res, t0, s, None)

            # ---- 2. section pages (Now Showing / Advance Booking ...) -------------
            if s.crawl_sections:
                for l in analyses[0].section_links:
                    if l not in self._sections:
                        self._sections.append(l)
                self._sections = self._sections[:6]
                for url in self._sections[:MAX_SECTION_PAGES]:
                    if url in fetched:
                        continue
                    fetched.add(url)
                    self._gap()
                    out = self._fetch_page(url, matcher, res)
                    if isinstance(out, PageFailure):
                        res.warnings.append(f"{url}: {out.error}")
                    elif out is not None:
                        analyses.append(out)
                        self._note_page_change(out, res)

            # ---- 3. follow the movie's own links (detail / booking pages) ---------
            follow: List[str] = []
            for pa in list(analyses):
                for u in pa.movie_links:
                    if u not in fetched and u not in follow:
                        follow.append(u)
            follow.sort(key=lambda u: (not same_site(u, s.site_url), len(u)))
            for url in follow[:MAX_FOLLOW_PAGES]:
                fetched.add(url)
                self._gap()
                out = self._fetch_page(url, matcher, res, trusted=True)
                if isinstance(out, PageFailure):
                    res.warnings.append(f"{url}: {out.error}")
                elif out is not None:
                    analyses.append(out)

            # ---- 4. legitimate JSON interfaces referenced by the page's own scripts
            title_in_html = any(pa.title_present for pa in analyses)
            if (not title_in_html) or self._cycle_no % 3 == 1:
                now = time.time()
                cands: List[str] = []
                for pa in analyses:
                    for u in pa.api_candidates:
                        if u not in cands and u not in fetched and self._api_dead.get(u, 0) < now:
                            cands.append(u)
                for url in cands[:MAX_API_PAGES]:
                    fetched.add(url)
                    self._gap()
                    out = self._fetch_page(url, matcher, res, api=True)
                    if isinstance(out, PageFailure):
                        if out.status in (404, 410, 403, 401) or out.kind in ("robots", "blocked"):
                            self._api_dead[url] = now + 3600
                        res.warnings.append(f"{url}: {out.error}")
                    elif out is not None:
                        analyses.append(out)

            verdict = evaluate(analyses, s.site_url)
            res.ok = True
            return self._finish(res, t0, s, verdict)
        except Exception as exc:
            log.exception("cycle failed")
            res.ok = False
            res.error_kind, res.error = "error", f"Unexpected error while checking: {exc!r}"
            return self._finish(res, t0, s, None)

    # ------------------------------------------------------------------ bookkeeping
    def _note_page_change(self, pa: PageAnalysis, res: CycleResult) -> None:
        prev = self._page_state.get(pa.url)
        now = time.time()
        lines = set(pa.lines)
        if prev is None:
            self._page_state[pa.url] = {"hash": pa.page_hash, "lines": lines, "logged": 0.0}
            return
        if prev["hash"] != pa.page_hash:
            added = [l for l in pa.lines if l not in prev["lines"] and len(l) >= 8 and not l.replace(" ", "").isdigit()]
            removed = [l for l in prev["lines"] if l not in lines and len(l) >= 8]
            prev["hash"], prev["lines"] = pa.page_hash, lines
            if (added or removed) and now - prev["logged"] > 600:
                prev["logged"] = now
                host = urlparse(pa.url).netloc or pa.url
                sample = (added or removed)[0][:90]
                self._emit("page_changed", "info",
                           f"Page text changed on {host}{urlparse(pa.url).path} "
                           f"(+{len(added)}/-{len(removed)} lines): \"{sample}\"",
                           {"url": pa.url})

    def _finish(self, res: CycleResult, t0: float, s: Settings, verdict: Optional[Verdict]) -> CycleResult:
        res.duration_ms = int((time.monotonic() - t0) * 1000)
        now = time.time()
        self._last_check_ts = now
        host = urlparse(s.site_url).netloc or s.site_url
        self.last_result = res

        if res.ok and verdict is not None:
            res.verdict = verdict
            recovered = self._failures > 0
            self.db.add_check(True, res.duration_ms, res.requests, verdict.level, verdict.score, ts=now)
            if recovered:
                self._emit("recovered", "info", f"Website reachable again after {self._failures} failed check(s)")
            self._failures = 0
            self._last_error_kind = ""
            self._last_error_msg = ""
            self._last_retry_after = 0
            self._set_state("paused" if self._paused else "monitoring")
            for w in res.warnings:
                if w:
                    self._emit("warning", "warn", f"Partial problem: {w}")
            self._emit("check", "info",
                       f"Checked {host}: {res.requests} page(s) in {res.duration_ms/1000:.1f}s - {verdict.text}")
            # meaningful changes
            old = self._last_verdict
            for ch in diff_verdicts(old, verdict):
                if ch["kind"] == "baseline":
                    continue
                lvl = "change"
                self._emit(ch["kind"], lvl, ch["message"], {"url": ch.get("url", "")})
            self._last_verdict = verdict
            self.db.kv_set("last_verdict", verdict.to_dict())
            # alert decision (de-duplicated, persisted)
            alert = self.decider.decide(verdict, s.confirm_checks, s.alert_on_new_showtimes, s.movie_title)
            if alert:
                self._emit("alert", "alert", f"{alert.title} - {alert.booking_url}",
                           {"url": alert.booking_url, "kind": alert.kind, "reasons": alert.reasons,
                            "showtimes": alert.showtimes, "score": alert.score})
                try:
                    self.on_alert(alert)
                except Exception:
                    log.exception("on_alert callback failed")
            self._publish()
            return res

        # ---- failure -----------------------------------------------------------
        self._failures += 1
        self.db.add_check(False, res.duration_ms, res.requests, 0, 0, error=res.error, ts=now)
        self._last_error_kind = res.error_kind
        self._last_retry_after = res.retry_after
        msg = res.error or "Unknown error"
        repeat = (msg == self._last_error_msg)
        self._last_error_msg = msg
        state = {"connection": "offline", "ssl": "offline", "timeout": "error",
                 "blocked": "blocked", "rate_limited": "blocked", "robots": "blocked"}.get(res.error_kind, "error")
        self._set_state(state)
        notify = (self._failures == 3 and state in ("offline", "error")) or \
                 (self._failures == 1 and state == "blocked")
        if not repeat or notify or self._failures % 10 == 0:
            prefix = {"offline": "No internet / site unreachable",
                      "blocked": "Access problem", "error": "Check failed"}.get(state, "Check failed")
            self._emit("error", "error", f"{prefix}: {msg}", {"kind": res.error_kind, "notify": notify,
                                                                 "failures": self._failures})
        return res


# --------------------------------------------------------------------------- helpers


@dataclass
class PageFailure:
    kind: str
    error: str
    status: int = 0
    retry_after: int = 0


def fr_to_failure(fr: FetchResult) -> PageFailure:
    return PageFailure(kind=fr.error_kind or "error", error=fr.error or f"HTTP {fr.status}",
                       status=fr.status, retry_after=fr.retry_after)
