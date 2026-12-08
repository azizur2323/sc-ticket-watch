"""Website parser: turns HTML / JSON into evidence about one specific movie.

Nothing here decides whether to alert. It only extracts facts:
  * where the movie title appears (the "card" around it, or the whole page for a movie page)
  * whether an *enabled* booking button / booking link is attached to that movie
  * whether real showtimes or a seat-selection step are present
  * whether text such as "Coming Soon" says booking is NOT open yet
  * structured data (JSON-LD, embedded JSON, API responses) about the movie
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

# --------------------------------------------------------------------------- helpers


def normalize(text: str) -> str:
    text = unquote(text or "").lower()
    text = re.sub(r"[^a-z0-9\u0980-\u09ff]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class TitleMatcher:
    def __init__(self, title: str, aliases=()):
        phrases = {normalize(title)} | {normalize(a) for a in aliases}
        phrases.discard("")
        self.phrases = sorted(phrases, key=len, reverse=True)

    def matches(self, text: str) -> bool:
        if not text:
            return False
        n = f" {normalize(text)} "
        return any(f" {p} " in n for p in self.phrases)


_SECOND_LEVEL = {"com", "net", "org", "gov", "edu", "co", "ac"}


def registrable(host: str) -> str:
    host = (host or "").lower()
    if re.fullmatch(r"[\d.]+", host) or ":" in host:
        return host
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def same_site(a: str, b: str) -> bool:
    return registrable(urlparse(a).hostname or "") == registrable(urlparse(b).hostname or "")


CTA_RE = re.compile(
    r"\b(book(ing)?(\s+(now|tickets?|a\s+ticket|seats?|show|here))?|buy(\s+(now|tickets?|a\s+ticket))?|"
    r"get\s+tickets?|purchase(\s+tickets?)?|reserve(\s+seats?)?|select\s+(seats?|show\s?times?)|"
    r"choose\s+seats?|order\s+tickets?|টিকিট\s*(কিনুন|বুক))\b", re.I)
NOT_YET_RE = re.compile(
    r"coming\s+soon|notify\s+me|remind\s+me|stay\s+tuned|booking[s]?\s+(will\s+)?(open|start|begin)|"
    r"bookings?\s+(open|start)s?\s+(soon|on)|advance\s+booking\s+(will|to|opens?\s+soon)|"
    r"tickets?\s+(will\s+be|to\s+be|are\s+not\s+yet|not\s+yet)\s+(available|on\s+sale)|"
    r"not\s+(yet\s+)?(open|available)\s+for\s+booking|no\s+(shows?|showtimes?|sessions?)\s+(available|found|scheduled)|"
    r"tickets?\s+(available\s+)?soon|opening\s+soon|শীঘ্রই|আসছে", re.I)
BOOKING_URL_RE = re.compile(
    r"(book|ticket|seat|show-?time|checkout|reserve|purchase|\bbuy|session|schedule|order|cart)", re.I)
EXCLUDE_URL_RE = re.compile(
    r"^(mailto:|tel:|javascript:|#)|facebook\.com|twitter\.com|//x\.com|instagram\.com|youtube\.com|youtu\.be|"
    r"linkedin\.com|wa\.me|whatsapp|play\.google|apps\.apple|tiktok|/terms|/privacy|/faq|/about|/contact|"
    r"/gift|/career|/refund|ticket-?pric|ticketing-?polic|/trailer", re.I)
TIME_RE = re.compile(r"(?<![\d:])((?:[01]?\d|2[0-3]):[0-5]\d)\s?([AaPp]\.?[Mm]\.?)?(?![\d:])")
HOURS_RE = re.compile(r"\b(open(ing)?|closes?|closing|hours|daily|office|counter|call|helpline|from\s+\d)", re.I)
SHOW_CTX_RE = re.compile(r"show\s?times?|screening|sessions?|\bhall\b|\bscreen\s?\d|\b(2d|3d|4dx|imax)\b", re.I)
SEAT_RE = re.compile(r"select\s+(your\s+)?seats?|choose\s+(your\s+)?seats?|seat\s?map|seat\s+selection|pick\s+your\s+seats?", re.I)
DISABLED_CLASS_RE = re.compile(r"(^|[\s_-])(disabled|inactive|soldout|sold-out|unavailable)($|[\s_-])")

SHOW_KEYS = {"showtimes", "show_times", "showtime", "sessions", "shows", "screenings", "schedule",
             "schedules", "slots", "performances", "show_list", "showlist"}
BOOKABLE_KEYS = {"bookable", "isbookable", "is_bookable", "booking_open", "bookingopen", "isbookingopen",
                 "is_booking_open", "ticket_available", "ticketavailable", "tickets_available",
                 "ticketsavailable", "available_for_booking", "advance_booking", "advancebooking",
                 "book_now", "booknow", "canbook", "can_book", "is_booking_available", "booking_available",
                 "bookingavailable", "is_advance_booking"}
TITLE_KEYS = {"title", "name", "movie", "moviename", "movie_name", "film", "filmname", "film_name",
              "movietitle", "movie_title", "headline", "slug", "alias"}
OFFER_OK = ("instock", "preorder", "presale", "limitedavailability", "onlineonly")
OFFER_NO = ("soldout", "outofstock", "discontinued")


# --------------------------------------------------------------------------- data classes


@dataclass
class Link:
    href: str
    text: str
    disabled: bool
    is_cta: bool
    booking_like: bool
    same_site: bool
    is_button_only: bool


@dataclass
class Scope:
    kind: str                         # "card" (listing) | "page" (movie / booking page)
    source_url: str
    text: str
    links: List[Link] = field(default_factory=list)
    showtimes: List[str] = field(default_factory=list)
    not_yet: bool = False
    not_yet_text: str = ""
    seat_hint: bool = False

    @property
    def cta_links(self) -> List[Link]:
        return [l for l in self.links if l.is_cta and not l.disabled and l.href]

    @property
    def cta_buttons(self) -> List[Link]:
        return [l for l in self.links if l.is_cta and not l.disabled and not l.href]


@dataclass
class JsonEvidence:
    kind: str        # showtimes | bookable | bookable_false | offer_ok | offer_closed | booking_url | listed
    detail: str = ""
    url: str = ""


@dataclass
class PageAnalysis:
    url: str
    title_present: bool = False
    is_movie_page: bool = False
    scopes: List[Scope] = field(default_factory=list)
    movie_links: List[str] = field(default_factory=list)
    section_links: List[str] = field(default_factory=list)
    api_candidates: List[str] = field(default_factory=list)
    json_evidence: List[JsonEvidence] = field(default_factory=list)
    lines: List[str] = field(default_factory=list)
    page_hash: str = ""


# --------------------------------------------------------------------------- HTML


def _text(tag: Tag, sep=" ") -> str:
    return tag.get_text(sep, strip=True)


def _link_from(tag: Tag, base_url: str) -> Link:
    text = _text(tag) or tag.get("aria-label") or tag.get("title") or tag.get("value") or ""
    text = re.sub(r"\s+", " ", str(text)).strip()
    href = (tag.get("href") or tag.get("data-href") or tag.get("data-url") or tag.get("data-link") or "").strip()
    if not href and tag.name == "button":
        form = tag.find_parent("form")
        if form is not None and form.get("action"):
            href = form.get("action").strip()
    cls = " ".join(tag.get("class") or []).lower()
    disabled = (tag.has_attr("disabled") or str(tag.get("aria-disabled", "")).lower() == "true"
                or bool(DISABLED_CLASS_RE.search(cls)))
    real = bool(href) and not href.startswith(("#", "javascript:", "mailto:", "tel:"))
    abs_url = urljoin(base_url, href) if real else ""
    is_cta = bool(text) and len(text) <= 40 and bool(CTA_RE.search(text))
    if not is_cta and text and len(text) <= 40 and tag.name in ("a", "button") and re.search(r"(book|buy)", cls):
        is_cta = True
    excluded = bool(abs_url) and bool(EXCLUDE_URL_RE.search(abs_url))
    p = urlparse(abs_url) if abs_url else None
    booking_like = bool(abs_url) and not excluded and (
        bool(BOOKING_URL_RE.search((p.path or "") + "?" + (p.query or "")))
        or (is_cta and not same_site(abs_url, base_url)))
    return Link(href=abs_url, text=text, disabled=disabled, is_cta=is_cta and not excluded,
                booking_like=booking_like, same_site=bool(abs_url) and same_site(abs_url, base_url),
                is_button_only=(not real))


def _clickables(el: Tag):
    out = []
    if el.name in ("a", "button"):
        out.append(el)
    out.extend(el.find_all(["a", "button"]))
    inputs = el.find_all("input", attrs={"type": re.compile("^(submit|button)$", re.I)})
    out.extend(inputs)
    return out


def _cta_count(el: Tag, base_url: str) -> int:
    n = 0
    for c in _clickables(el):
        t = (_text(c) or c.get("value") or c.get("aria-label") or "").strip()
        if t and len(t) <= 40 and CTA_RE.search(t):
            n += 1
    return n


def _is_repeated(el: Tag) -> bool:
    p = el.parent
    if not isinstance(p, Tag):
        return False
    sig = (el.name, tuple(el.get("class") or []))
    n = sum(1 for c in p.children if isinstance(c, Tag) and (c.name, tuple(c.get("class") or [])) == sig)
    return n >= 2


def _find_card(el: Tag, base_url: str) -> Tag:
    cur, best = el, el
    for _ in range(8):
        if not isinstance(cur, Tag) or cur.name in ("body", "html", "[document]"):
            break
        if len(_text(cur)) > 1500:
            break
        n = _cta_count(cur, base_url)
        if n >= 3:
            break
        best = cur
        if n >= 1 or _is_repeated(cur):
            break
        cur = cur.parent
    return best


def extract_showtimes(scope_el: Tag) -> List[str]:
    block = scope_el.get_text("\n", strip=True)
    times: List[str] = []
    for line in block.splitlines():
        if HOURS_RE.search(line):
            continue
        for m in TIME_RE.finditer(line):
            t = m.group(1)
            suffix = (m.group(2) or "").replace(".", "").upper()
            times.append(f"{t} {suffix}".strip())
    distinct = sorted(set(times))
    if len(distinct) >= 2 or (len(distinct) == 1 and SHOW_CTX_RE.search(block)):
        return distinct
    return []


def _build_scope(el: Tag, kind: str, base_url: str) -> Scope:
    text = re.sub(r"\s+", " ", _text(el))
    links = [_link_from(c, base_url) for c in _clickables(el)]
    # de-duplicate (button wrapped in anchor etc.)
    seen: Set[tuple] = set()
    uniq = []
    for l in links:
        k = (l.href, l.text, l.disabled)
        if k not in seen:
            seen.add(k)
            uniq.append(l)
    # On a movie/booking page the whole <main> also holds "related movies" etc., so only the
    # opening part (title / hero area) is allowed to say "coming soon". Cards are small already.
    m = NOT_YET_RE.search(text[:900] if kind == "page" else text)
    return Scope(kind=kind, source_url=base_url, text=text[:600], links=uniq,
                 showtimes=extract_showtimes(el), not_yet=bool(m),
                 not_yet_text=m.group(0) if m else "", seat_hint=bool(SEAT_RE.search(text)))


def _strip_chrome(soup: BeautifulSoup) -> None:
    for t in soup.find_all(["nav", "footer", "aside"]):
        t.decompose()
    for t in soup.find_all("header"):
        if t.parent is not None and t.parent.name in ("body", "html", "[document]"):
            t.decompose()
    for t in soup.find_all(attrs={"role": re.compile("^(navigation|banner|contentinfo)$", re.I)}):
        t.decompose()


def _json_blobs(soup: BeautifulSoup) -> List[Any]:
    docs = []
    for s in soup.find_all("script"):
        typ = (s.get("type") or "").lower()
        if typ in ("application/ld+json", "application/json") or s.get("id") in ("__NEXT_DATA__", "__NUXT_DATA__"):
            raw = s.string or s.get_text()
            try:
                docs.append(json.loads(raw))
            except Exception:
                continue
    return docs


API_PATH_RE = re.compile(r"""["'`]((?:https?://[^"'`\s<>]+)?/(?:api|wp-json|graphql)[^"'`\s<>]*)["'`]""", re.I)
STATIC_EXT_RE = re.compile(r"\.(js|css|png|jpe?g|gif|svg|webp|ico|woff2?|ttf|map|mp4)(\?|$)", re.I)


def _api_candidates(soup: BeautifulSoup, base_url: str) -> List[str]:
    found: List[str] = []
    for s in soup.find_all("script"):
        if s.get("src"):
            continue
        for m in API_PATH_RE.finditer(s.string or s.get_text() or ""):
            u = urljoin(base_url, m.group(1))
            if same_site(u, base_url) and not STATIC_EXT_RE.search(u) and u not in found:
                found.append(u)
    for t in soup.find_all(attrs={"data-api": True}):
        u = urljoin(base_url, t["data-api"])
        if same_site(u, base_url) and u not in found:
            found.append(u)
    return found[:8]


SECTION_RE = re.compile(r"(now[\s_-]?showing|advance|upcoming|coming[\s_-]?soon|movies?|showtimes?|booking|tickets?)", re.I)


def analyze_html(html: str, url: str, matcher: TitleMatcher, trusted: bool = False) -> PageAnalysis:
    """trusted=True means we reached this page by following a link that belongs to the movie."""
    soup = BeautifulSoup(html or "", "html.parser")
    pa = PageAnalysis(url=url)

    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()

    # structured data first (before scripts are removed)
    pa.api_candidates = _api_candidates(soup, url)
    for doc in _json_blobs(soup):
        pa.json_evidence.extend(scan_json(doc, matcher, url))

    # section pages worth crawling (same site only)
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"])
        if not same_site(href, url) or href.rstrip("/") == url.rstrip("/") or EXCLUDE_URL_RE.search(href):
            continue
        label = _text(a)
        path = urlparse(href).path
        if (len(label) <= 30 and SECTION_RE.search(label)) and len(path.strip("/").split("/")) <= 2:
            if href not in pa.section_links:
                pa.section_links.append(href)

    for t in soup.find_all(["script", "style", "noscript", "template"]):
        t.decompose()
    for t in soup.find_all(attrs={"hidden": True}):
        t.decompose()

    page_title = _text(soup.title) if soup.title else ""
    h1 = " ".join(_text(h) for h in soup.find_all("h1"))
    og = soup.find("meta", attrs={"property": "og:title"})
    og_title = og.get("content", "") if og else ""
    pa.is_movie_page = (matcher.matches(page_title) or matcher.matches(h1) or matcher.matches(og_title)
                        or matcher.matches(url))

    lines, seen = [], set()
    for ln in soup.get_text("\n").splitlines():
        ln = re.sub(r"\s+", " ", ln).strip()
        if ln and ln not in seen:
            seen.add(ln)
            lines.append(ln)
    pa.lines = lines[:600]
    pa.page_hash = hashlib.sha1("\n".join(pa.lines).encode("utf-8", "ignore")).hexdigest()
    pa.title_present = any(matcher.matches(l) for l in pa.lines) or pa.is_movie_page

    if pa.is_movie_page or trusted:
        _strip_chrome(soup)
        root = soup.find("main") or soup.body or soup
        scope = _build_scope(root, "page", url)
        pa.scopes.append(scope)
        for l in scope.links:
            if l.same_site and l.href and (l.is_cta or l.booking_like) and l.href not in pa.movie_links:
                pa.movie_links.append(l.href)
    else:
        done: Set[int] = set()
        for node in soup.find_all(string=True):
            if isinstance(node, NavigableString) and matcher.matches(str(node)) and node.parent is not None:
                el = node.parent
                if el.name in ("title", "head", "meta"):
                    continue
                card = _find_card(el, url)
                if id(card) in done:
                    continue
                done.add(id(card))
                scope = _build_scope(card, "card", url)
                pa.scopes.append(scope)
                # links that belong to this movie (wrapping anchor, slug match, or CTA)
                anchors = list(_clickables(card))
                parent_a = el.find_parent("a")
                if parent_a is not None:
                    anchors.append(parent_a)
                for a in anchors:
                    li = _link_from(a, url)
                    if li.href and li.same_site and not EXCLUDE_URL_RE.search(li.href) and (
                            li.is_cta or matcher.matches(li.text) or matcher.matches(li.href)
                            or a is parent_a):
                        if li.href not in pa.movie_links:
                            pa.movie_links.append(li.href)
    return pa


# --------------------------------------------------------------------------- JSON


def _truthy(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "yes", "open", "1", "available", "y"):
            return True
        if s in ("false", "no", "closed", "0", "unavailable", "n", "not available"):
            return False
    return None


def _walk(obj: Any):
    yield obj
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _dict_is_movie(d: dict, matcher: TitleMatcher) -> bool:
    for k, v in d.items():
        if isinstance(v, str) and k.lower() in TITLE_KEYS and matcher.matches(v):
            return True
    return False


def scan_json(doc: Any, matcher: TitleMatcher, base_url: str) -> List[JsonEvidence]:
    out: List[JsonEvidence] = []
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except Exception:
            return out
    seen_movie: Set[int] = set()

    def visit_movie(md: dict):
        if id(md) in seen_movie:
            return
        seen_movie.add(id(md))
        out.append(JsonEvidence("listed", "title found in structured data"))
        for node in _walk(md):
            if not isinstance(node, dict):
                continue
            for k, v in node.items():
                lk = str(k).lower()
                if lk in SHOW_KEYS and isinstance(v, (list, dict)) and len(v) > 0:
                    out.append(JsonEvidence("showtimes", f"'{k}' has {len(v)} entries"))
                elif lk in BOOKABLE_KEYS:
                    t = _truthy(v)
                    if t is True:
                        out.append(JsonEvidence("bookable", f"{k}={v}"))
                    elif t is False:
                        out.append(JsonEvidence("bookable_false", f"{k}={v}"))
                elif "booking" in lk and lk.endswith(("status", "state")) and isinstance(v, str):
                    s = v.lower()
                    if re.search(r"coming|closed|not|upcoming|soon", s):
                        out.append(JsonEvidence("bookable_false", f"{k}={v}"))
                    elif re.search(r"open|available|on[_ ]?sale|live", s):
                        out.append(JsonEvidence("bookable", f"{k}={v}"))
                elif lk == "availability" and isinstance(v, str):
                    s = v.lower().rsplit("/", 1)[-1]
                    if any(s.endswith(x) for x in OFFER_OK):
                        out.append(JsonEvidence("offer_ok", f"availability={v}"))
                    elif any(s.endswith(x) for x in OFFER_NO):
                        out.append(JsonEvidence("offer_closed", f"availability={v}"))
                elif isinstance(v, str) and any(x in lk for x in ("url", "link", "href")) and \
                        BOOKING_URL_RE.search(v) and not EXCLUDE_URL_RE.search(v):
                    out.append(JsonEvidence("booking_url", f"{k}", urljoin(base_url, v)))

    for node in _walk(doc):
        if isinstance(node, dict) and _dict_is_movie(node, matcher):
            visit_movie(node)
    return out


def analyze_json_text(text: str, url: str, matcher: TitleMatcher) -> PageAnalysis:
    pa = PageAnalysis(url=url)
    try:
        doc = json.loads(text)
    except Exception:
        return pa
    pa.json_evidence = scan_json(doc, matcher, url)
    pa.title_present = bool(pa.json_evidence)
    pa.page_hash = hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()
    return pa
