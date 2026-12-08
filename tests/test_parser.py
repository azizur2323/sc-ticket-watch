import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sctw.detector import evaluate  # noqa: E402
from sctw.parser import TitleMatcher, analyze_html, analyze_json_text  # noqa: E402

M = TitleMatcher("Avengers: Doomsday", ["Avengers Doomsday"])
BASE = "https://example.test/"


def verdict(html, url=BASE, trusted=False):
    return evaluate([analyze_html(html, url, M, trusted=trusted)], BASE)


class TestParser(unittest.TestCase):
    def test_neighbour_cards_do_not_leak(self):
        html = """<div class=row>
          <div class=card><h3>Avengers: Doomsday</h3><span>Coming Soon</span></div>
          <div class=card><h3>Other Movie</h3><a href="/booking/other">Book Now</a></div>
          <div class=card><h3>Third Movie</h3><a href="/booking/third">Book Now</a></div></div>"""
        self.assertEqual(verdict(html).level, 1)

    def test_nav_and_footer_book_buttons_ignored_on_movie_page(self):
        html = """<html><head><title>Avengers: Doomsday</title></head><body>
          <nav><a href="/booking">Book Tickets</a></nav><main><h1>Avengers: Doomsday</h1>
          <p>Synopsis only.</p></main><footer><a href="/booking">Buy Tickets</a></footer></body></html>"""
        v = verdict(html)
        self.assertLessEqual(v.level, 1, v.reasons)

    def test_cinema_opening_hours_are_not_showtimes(self):
        html = """<main><h1>Avengers: Doomsday</h1><p>Counter open 10:00 AM to 10:00 PM</p></main>"""
        v = verdict(html, url=BASE + "movie/avengers-doomsday")
        self.assertEqual(v.showtimes, [])
        self.assertLessEqual(v.level, 1)

    def test_real_showtimes_confirm(self):
        html = """<main><h1>Avengers: Doomsday</h1><ul><li>10:30 AM Hall 1 3D</li><li>2:00 PM Hall 2</li></ul>
                  <a href="/book/123">Book Now</a></main>"""
        v = verdict(html, url=BASE + "movie/avengers-doomsday")
        self.assertEqual(v.level, 3, v.reasons)

    def test_disabled_and_hash_buttons_do_not_count(self):
        html = """<div class=card><h3>Avengers: Doomsday</h3><a class="btn disabled" href="/book/1">Book Now</a>
                  <a href="#">Book Tickets</a></div>"""
        self.assertEqual(verdict(html).level, 1)

    def test_bengali_and_punctuation_variants_match(self):
        for t in ("AVENGERS : DOOMSDAY", "Avengers Doomsday (3D)", "avengers-doomsday"):
            self.assertTrue(M.matches(t), t)
        self.assertFalse(M.matches("Doomsday Clock"))

    def test_json_ld_offer_in_stock(self):
        html = """<html><head><title>x</title><script type="application/ld+json">
        {"@type":"Movie","name":"Avengers: Doomsday","offers":{"@type":"Offer","availability":"https://schema.org/InStock","url":"/booking/ad"}}
        </script></head><body><p>hi</p></body></html>"""
        v = verdict(html)
        self.assertEqual(v.level, 3, v.reasons)

    def test_json_sold_out_or_false_is_not_available(self):
        pa = analyze_json_text('{"movies":[{"title":"Avengers: Doomsday","bookable":false}]}', BASE + "api/x", M)
        v = evaluate([pa], BASE)
        self.assertLessEqual(v.level, 1)


if __name__ == "__main__":
    unittest.main()
