"""Change detection and alert decisions.

evaluate()      -> combines evidence from all pages into one Verdict (level 0-3)
diff_verdicts() -> human-readable list of meaningful changes between two verdicts
AlertDecider    -> decides if/when to alert, with persistent de-duplication

Levels
  0 NOT_LISTED  the movie title was not found anywhere we looked
  1 LISTED      title found, but booking is not open (or only a generic button exists)
  2 POSSIBLE    an enabled booking button/link is attached to the movie (not yet confirmed)
  3 AVAILABLE   confirmed: real showtimes, seat selection, or structured data says it is bookable
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .database import Database
from .parser import PageAnalysis

LEVEL_NAMES = {0: "NOT_LISTED", 1: "LISTED", 2: "POSSIBLE", 3: "AVAILABLE"}
LEVEL_TEXT = {
    0: "Not listed on the website yet",
    1: "Listed, but booking is not open",
    2: "Booking button detected (unconfirmed)",
    3: "Tickets are available",
}


@dataclass
class Verdict:
    level: int = 0
    score: int = 0
    reasons: List[str] = field(default_factory=list)
    booking_urls: List[str] = field(default_factory=list)
    best_url: str = ""
    showtimes: List[str] = field(default_factory=list)
    movie_urls: List[str] = field(default_factory=list)
    not_yet: bool = False
    cta_texts: List[str] = field(default_factory=list)
    signature: str = ""

    @property
    def name(self) -> str:
        return LEVEL_NAMES[self.level]

    @property
    def text(self) -> str:
        return LEVEL_TEXT[self.level]

    def to_dict(self) -> dict:
        return {"level": self.level, "score": self.score, "reasons": self.reasons,
                "booking_urls": self.booking_urls, "best_url": self.best_url,
                "showtimes": self.showtimes, "movie_urls": self.movie_urls,
                "not_yet": self.not_yet, "cta_texts": self.cta_texts, "signature": self.signature}

    @staticmethod
    def from_dict(d: Optional[dict]) -> "Verdict":
        v = Verdict()
        if d:
            for k, val in d.items():
                if hasattr(v, k):
                    setattr(v, k, val)
        return v


CONFIRMING = {"page_showtimes", "page_seats", "json_showtimes", "json_bookable", "json_offer"}


def evaluate(analyses: List[PageAnalysis], site_url: str) -> Verdict:
    signals: Dict[str, int] = {}
    reasons: List[str] = []
    urls: List[str] = []
    cta_urls: List[str] = []
    cta_label: Dict[str, str] = {}
    showtimes: List[str] = []
    movie_urls: List[str] = []
    cta_texts: List[str] = []
    not_yet = False
    not_yet_confirm_penalty = 0

    def add(name: str, pts: int, why: str):
        if name not in signals or pts > signals[name]:
            signals[name] = pts
        if why not in reasons:
            reasons.append(why)

    def add_url(u: str, is_cta=False, label: str = ""):
        if label and u and u not in cta_label:
            cta_label[u] = label
        if u and u not in urls:
            urls.append(u)
        if is_cta and u and u not in cta_urls:
            cta_urls.append(u)

    for pa in analyses:
        if pa.title_present:
            add("listed", 10, f"Movie title found on {pa.url}")
        for u in pa.movie_links:
            if u not in movie_urls:
                movie_urls.append(u)
        for sc in pa.scopes:
            is_page = sc.kind == "page"
            if sc.not_yet:
                not_yet = True
                add("not_yet", -45, f"Page says '{sc.not_yet_text}'")
            for l in sc.cta_links:
                if l.text and l.text not in cta_texts:
                    cta_texts.append(l.text)
                if l.booking_like:
                    add("cta_booking_link", 40 if is_page else 55, f"Enabled '{l.text}' link to {l.href}")
                    add_url(l.href, True, l.text)
                elif l.same_site:
                    add("cta_plain_link", 30 if is_page else 35, f"'{l.text}' link to {l.href}")
                    add_url(l.href, True, l.text)
                else:
                    add("cta_external", 40, f"'{l.text}' link to external site {l.href}")
                    add_url(l.href, True, l.text)
            for l in sc.cta_buttons:
                if l.text and l.text not in cta_texts:
                    cta_texts.append(l.text)
                add("cta_button", 25, f"Enabled '{l.text}' button")
            for l in sc.links:
                if l.booking_like and not l.disabled and l.href:
                    add("booking_url", 20, f"Booking-style link: {l.href}")
                    add_url(l.href)
            if sc.showtimes:
                for t in sc.showtimes:
                    if t not in showtimes:
                        showtimes.append(t)
                if is_page:
                    add("page_showtimes", 55, f"Showtimes listed ({', '.join(sc.showtimes[:4])})")
                else:
                    add("card_showtimes", 30, f"Showtimes next to the title ({', '.join(sc.showtimes[:3])})")
            if is_page and sc.seat_hint:
                add("page_seats", 45, "Seat-selection step found")
        for ev in pa.json_evidence:
            if ev.kind == "listed":
                add("listed", 10, "Movie found in structured data")
            elif ev.kind == "showtimes":
                add("json_showtimes", 55, f"Structured data: {ev.detail}")
            elif ev.kind == "bookable":
                add("json_bookable", 50, f"Structured data: {ev.detail}")
            elif ev.kind == "offer_ok":
                add("json_offer", 50, f"Structured data: {ev.detail}")
            elif ev.kind == "booking_url":
                add("json_url", 20, f"Structured data booking URL {ev.url}")
                add_url(ev.url, True)
            elif ev.kind in ("bookable_false", "offer_closed"):
                add("json_negative", -40, f"Structured data says not open: {ev.detail}")

    confirmed = any(k in signals for k in CONFIRMING)
    if "not_yet" in signals and confirmed:
        signals["not_yet"] = -15
    score = max(0, min(100, sum(signals.values())))

    if not any(pa.title_present for pa in analyses) and "listed" not in signals:
        level = 0
    elif confirmed and score >= 60:
        level = 3
    elif not_yet:
        level = 1          # the site itself says booking is not open, and nothing confirms otherwise
    elif score >= 60:
        level = 2
    else:
        level = 1

    best = ""
    if level >= 2:
        cta_urls.sort(key=lambda u: 0 if re.search(r"book|buy|ticket|purchase", cta_label.get(u, ""), re.I) else 1)
        best = (cta_urls[0] if cta_urls else (urls[0] if urls else (movie_urls[0] if movie_urls else site_url)))
    v = Verdict(level=level, score=score, reasons=reasons[:12], booking_urls=sorted(urls),
                best_url=best, showtimes=sorted(showtimes), movie_urls=sorted(movie_urls),
                not_yet=not_yet, cta_texts=sorted(cta_texts))
    sig = json.dumps({"l": v.level, "u": v.booking_urls, "s": v.showtimes, "m": v.movie_urls,
                      "n": v.not_yet, "c": v.cta_texts}, sort_keys=True)
    v.signature = hashlib.sha1(sig.encode()).hexdigest()[:16]
    return v


def diff_verdicts(old: Optional[Verdict], new: Verdict) -> List[dict]:
    """Meaningful changes only (unrelated page noise is not part of the Verdict)."""
    out: List[dict] = []
    if old is None:
        out.append({"kind": "baseline", "message": f"First check: {new.text}"})
        return out
    if old.signature == new.signature:
        return out
    if old.level == 0 and new.level >= 1:
        out.append({"kind": "movie_listed", "message": "Movie title appeared on the website"})
    elif old.level >= 1 and new.level == 0:
        out.append({"kind": "movie_removed", "message": "Movie title is no longer found on the website"})
    if old.level != new.level and not (old.level == 0 and new.level >= 1) and new.level != 0:
        out.append({"kind": "state_change", "message": f"Status changed: {old.text} -> {new.text}"})
    for u in sorted(set(new.booking_urls) - set(old.booking_urls)):
        out.append({"kind": "booking_url_added", "message": f"New booking link: {u}", "url": u})
    for u in sorted(set(old.booking_urls) - set(new.booking_urls)):
        out.append({"kind": "booking_url_removed", "message": f"Booking link removed: {u}"})
    added = sorted(set(new.showtimes) - set(old.showtimes))
    gone = sorted(set(old.showtimes) - set(new.showtimes))
    if added or gone:
        bits = []
        if added:
            bits.append("added " + ", ".join(added[:6]))
        if gone:
            bits.append("removed " + ", ".join(gone[:6]))
        out.append({"kind": "showtimes_changed", "message": "Showtimes changed: " + "; ".join(bits)})
    if old.not_yet != new.not_yet:
        out.append({"kind": "status_text_changed",
                    "message": "'Coming soon' style text " + ("appeared" if new.not_yet else "disappeared")})
    if set(old.cta_texts) != set(new.cta_texts):
        out.append({"kind": "button_changed",
                    "message": f"Booking button text changed: {old.cta_texts or 'none'} -> {new.cta_texts or 'none'}"})
    if not out:
        out.append({"kind": "movie_links_changed", "message": "Movie links on the website changed"})
    return out


# --------------------------------------------------------------------------- alerts


@dataclass
class Alert:
    kind: str            # available | possible | confirmed | update
    title: str
    message: str
    booking_url: str
    detected_at: float
    level: int
    score: int
    reasons: List[str]
    showtimes: List[str]

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class AlertDecider:
    """Persistent de-duplication so you get ONE alert per availability episode."""

    KEY = "alert_state"

    def __init__(self, db: Database, rearm_after_checks: int = 3, emit=None):
        self.db = db
        self.rearm_after = rearm_after_checks
        self.emit = emit or (lambda kind, level, msg: db.add_event(kind, level, msg))

    def _state(self) -> dict:
        s = self.db.kv_get(self.KEY) or {}
        s.setdefault("alerted_level", 0)
        s.setdefault("alerted_urls", [])
        s.setdefault("streak", 0)
        s.setdefault("low_streak", 0)
        return s

    def reset(self) -> None:
        self.db.kv_set(self.KEY, {"alerted_level": 0, "alerted_urls": [], "streak": 0, "low_streak": 0})

    def decide(self, v: Verdict, confirm_checks: int, alert_on_new_showtimes: bool,
               movie_title: str, now: Optional[float] = None) -> Optional[Alert]:
        now = now or time.time()
        st = self._state()
        alert: Optional[Alert] = None

        if v.level >= 2:
            st["streak"] += 1
            st["low_streak"] = 0
        else:
            st["streak"] = 0
            st["low_streak"] += 1
            if st["alerted_level"] > 0 and st["low_streak"] >= self.rearm_after:
                st.update(alerted_level=0, alerted_urls=[])
                self.emit("rearmed", "info", "Availability disappeared; alerts re-armed for the next release")
            self.db.kv_set(self.KEY, st)
            return None

        url = v.best_url
        if v.level == 3 and st["alerted_level"] < 3:
            kind = "confirmed" if st["alerted_level"] == 2 else "available"
            alert = Alert(kind, f"TICKETS AVAILABLE: {movie_title}",
                          "Booking is open now! Tap to open the booking page.",
                          url, now, v.level, v.score, v.reasons, v.showtimes)
        elif v.level == 2 and st["alerted_level"] < 2 and st["streak"] >= confirm_checks:
            alert = Alert("possible", f"Booking may be open: {movie_title}",
                          "A booking button appeared next to the movie. Open it to check.",
                          url, now, v.level, v.score, v.reasons, v.showtimes)
        elif st["alerted_level"] >= 2 and alert_on_new_showtimes:
            new_urls = sorted(set(v.booking_urls) - set(st["alerted_urls"]))
            if new_urls:
                alert = Alert("update", f"New booking options: {movie_title}",
                              "More booking links/showtimes were added.",
                              new_urls[0], now, v.level, v.score, v.reasons, v.showtimes)

        if alert:
            st["alerted_level"] = max(st["alerted_level"], v.level)
            st["alerted_urls"] = sorted(set(st["alerted_urls"]) | set(v.booking_urls))
        elif st["alerted_level"] >= 2:
            st["alerted_urls"] = sorted(set(st["alerted_urls"]) | set(v.booking_urls)) \
                if not alert_on_new_showtimes else st["alerted_urls"]
        self.db.kv_set(self.KEY, st)
        return alert
