"""A tiny fake cinema website whose pages can be switched between 'phases'.
Used only by the tests - it lets us simulate every kind of website change."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OTHER_MOVIES = """
<div class="grid">
 <div class="movie-card"><h3>Resident Evil</h3><a class="btn" href="/movie/resident-evil">Book Now</a></div>
 <div class="movie-card"><h3>Dune: Part Three</h3><a class="btn" href="/movie/dune-3">Book Now</a></div>
 <div class="movie-card"><h3>Heart of the Beast</h3><a class="btn" href="/movie/heart-of-the-beast">Book Now</a></div>
</div>"""

NAV = """<header><nav><a href="/movies">Movies</a> <a href="/booking">Book Tickets</a>
<a href="/offers">Offers</a></nav></header>"""
FOOTER = "<footer>Open 10:00 AM - 10:00 PM daily. Call 16xxx. Buy tickets at the counter.</footer>"


def page(body: str, title="Star Cineplex", banner="Welcome") -> str:
    return (f"<html><head><title>{title}</title></head><body>{NAV}<main><p class='promo'>{banner}</p>"
            f"{body}</main>{FOOTER}</body></html>")


class State:
    def __init__(self):
        self.phase = "none"
        self.banner = "Welcome to Star Cineplex"
        self.http_status = 200
        self.blocked = False
        self.robots = ""
        self.hits = []
        self.lock = threading.Lock()


STATE = State()


def render(path: str):
    ph = STATE.phase
    if path == "/robots.txt":
        return (200, "text/plain", STATE.robots) if STATE.robots else (404, "text/plain", "")
    if path in ("/", "/index.html"):
        extra = ""
        if ph == "coming_soon":
            extra = ('<div class="movie-card"><h3>Avengers: Doomsday</h3>'
                     '<span class="tag">Coming Soon</span></div>')
        elif ph in ("generic_book", "no_showtimes"):
            extra = ('<div class="movie-card"><h3>Avengers: Doomsday</h3>'
                     '<a class="btn" href="/movie/avengers-doomsday">Book Now</a></div>')
        elif ph in ("open", "open_more"):
            extra = ('<div class="movie-card"><h3>Avengers: Doomsday</h3>'
                     '<a class="btn" href="/movie/avengers-doomsday">Details</a></div>')
        elif ph in ("possible", "possible_closed"):
            extra = ('<div class="movie-card"><h3>Avengers: Doomsday</h3>'
                     '<a class="btn" href="/booking/select?movie=avengers-doomsday">Book Tickets</a></div>')
        elif ph == "disabled":
            extra = ('<div class="movie-card"><h3>Avengers: Doomsday</h3>'
                     '<button class="btn disabled" disabled>Book Now</button></div>')
        elif ph == "js_only":
            return 200, "text/html", page('<div id="app"></div><script>fetch("/api/movies").then(r=>r.json())</script>',
                                           banner=STATE.banner)
        return 200, "text/html", page(OTHER_MOVIES + extra, banner=STATE.banner)
    if path == "/movies":
        return 200, "text/html", page("<h1>Now Showing</h1>" + OTHER_MOVIES, title="Movies")
    if path == "/movie/avengers-doomsday":
        if ph in ("generic_book", "no_showtimes", "coming_soon"):
            return 200, "text/html", page(
                "<h1>Avengers: Doomsday</h1><p>Doomsday is coming.</p><span>Coming Soon</span>"
                "<a href='/booking'>Book Tickets</a>", title="Avengers: Doomsday | Star Cineplex")
        if ph in ("open", "open_more"):
            shows = ["10:30 AM", "1:45 PM", "7:00 PM"] + (["10:00 PM"] if ph == "open_more" else [])
            lis = "".join(f"<li class='show'>{t} - Hall 2 3D <a href='/booking/seats?show={i}'>Select seats</a></li>"
                          for i, t in enumerate(shows))
            return 200, "text/html", page(
                f"<h1>Avengers: Doomsday</h1><h2>Showtimes</h2><ul>{lis}</ul><a href='/booking/avengers-doomsday'>Book Tickets</a>",
                title="Avengers: Doomsday | Star Cineplex")
        return 404, "text/html", "<h1>Not found</h1>"
    if path.startswith("/booking/select"):
        if ph == "possible":
            return 200, "text/html", page("<h1>Choose a showtime</h1>", title="Booking")
        if ph == "possible_closed":
            return 200, "text/html", page("<h1>Choose a showtime</h1><p>No shows available</p>", title="Booking")
        return 404, "text/html", "nf"
    if path == "/api/movies":
        if ph == "js_only":
            return 200, "application/json", json.dumps({"movies": [
                {"title": "Resident Evil", "bookable": True, "showtimes": [{"t": "1:00 PM"}]},
                {"title": "Avengers: Doomsday", "bookable": True,
                 "showtimes": [{"t": "10:30 AM"}, {"t": "4:00 PM"}],
                 "booking_url": "/booking/avengers-doomsday"}]})
        return 200, "application/json", json.dumps({"movies": [{"title": "Resident Evil", "bookable": True}]})
    if path in ("/booking", "/offers"):
        return 200, "text/html", page("<h1>Offers</h1>", title="Booking")
    return 404, "text/html", "<h1>Not found</h1>"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        with STATE.lock:
            STATE.hits.append(self.path)
        if STATE.blocked:
            body = b"<html><head><title>Just a moment...</title></head><body>cf-chl captcha</body></html>"
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if STATE.http_status != 200 and self.path != "/robots.txt":
            self.send_response(STATE.http_status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        code, ctype, body = render(self.path.split("?")[0] if not self.path.startswith("/booking/select") else self.path)
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class SimServer:
    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/"

    def start(self):
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
