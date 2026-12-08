"""End-to-end tests of the monitoring engine against a simulated website.
Run:  python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sim_server import STATE, SimServer  # noqa: E402

from sctw.database import Database  # noqa: E402
from sctw.engine import MonitorEngine, compute_delay  # noqa: E402
from sctw.settings import MIN_INTERVAL, Settings, SettingsManager  # noqa: E402


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = SimServer()
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def setUp(self):
        STATE.phase, STATE.banner, STATE.http_status, STATE.blocked, STATE.robots = \
            "none", "Welcome", 200, False, ""
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = SettingsManager(Path(self.tmp.name) / "settings.json")
        self.settings.update(site_url=self.server.url, movie_title="Avengers: Doomsday",
                             request_timeout=5, confirm_checks=2)
        self.db = Database(Path(self.tmp.name) / "h.db")
        self.events, self.alerts = [], []
        self.engine = self.make_engine()

    def make_engine(self):
        return MonitorEngine(self.settings, self.db, on_event=self.events.append,
                             on_alert=self.alerts.append, request_gap=0)

    def tearDown(self):
        self.engine.stop(1)
        self.db.close()
        self.tmp.cleanup()

    def cycle(self, n=1):
        r = None
        for _ in range(n):
            r = self.engine.run_cycle()
        return r

    def kinds(self):
        return [e["kind"] for e in self.events]


class TestDetection(Base):
    def test_full_release_story(self):
        # 1. movie not on site at all
        r = self.cycle()
        self.assertTrue(r.ok)
        self.assertEqual(r.verdict.level, 0)
        # 2. unrelated website change (banner text) -> must not alert
        STATE.banner = "Eid offers on popcorn combos!"
        r = self.cycle(2)
        self.assertEqual(r.verdict.level, 0)
        self.assertEqual(self.alerts, [])
        self.assertIn("page_changed", self.kinds())
        # 3. movie listed as Coming Soon -> change recorded, no alert
        STATE.phase = "coming_soon"
        r = self.cycle(2)
        self.assertEqual(r.verdict.level, 1)
        self.assertIn("movie_listed", self.kinds())
        self.assertEqual(self.alerts, [])
        # 4. generic 'Book Now' that leads to a Coming Soon page -> still no alert
        STATE.phase = "generic_book"
        r = self.cycle(3)
        self.assertLessEqual(r.verdict.level, 1, r.verdict.reasons)
        self.assertEqual(self.alerts, [])
        # 5. booking really opens: showtimes + seat selection -> exactly one alert
        STATE.phase = "open"
        r = self.cycle()
        self.assertEqual(r.verdict.level, 3, r.verdict.reasons)
        self.assertEqual(len(self.alerts), 1)
        a = self.alerts[0]
        self.assertEqual(a.kind, "available")
        self.assertIn("/booking", a.booking_url)
        self.assertGreater(a.detected_at, 0)
        self.assertIn("showtimes_changed", self.kinds())
        # 6. many more checks -> NO duplicate alerts
        self.cycle(5)
        self.assertEqual(len(self.alerts), 1)
        # 7. more showtimes added later -> one 'update' alert only for new booking links
        STATE.phase = "open_more"
        self.cycle(3)
        self.assertLessEqual(len(self.alerts), 2)
        n = len(self.alerts)
        self.cycle(3)
        self.assertEqual(len(self.alerts), n)

    def test_disabled_button_is_not_availability(self):
        STATE.phase = "disabled"
        r = self.cycle(3)
        self.assertEqual(r.verdict.level, 1)
        self.assertEqual(self.alerts, [])

    def test_booking_page_that_says_no_shows_is_not_an_alert(self):
        STATE.phase = "possible_closed"   # Book button exists, but its page says "No shows available"
        r = self.cycle(4)
        self.assertEqual(r.verdict.level, 1, r.verdict.reasons)
        self.assertEqual(self.alerts, [])

    def test_possible_alert_needs_two_consecutive_checks(self):
        STATE.phase = "possible"          # Book link to a booking page, but nothing confirms it yet
        self.cycle()
        self.assertEqual(self.alerts, [])
        self.cycle()
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(self.alerts[0].kind, "possible")
        self.cycle(4)
        self.assertEqual(len(self.alerts), 1)

    def test_js_loaded_data_via_json_interface(self):
        STATE.phase = "js_only"           # HTML has no movie; the page's own script calls /api/movies
        r = self.cycle()
        self.assertEqual(r.verdict.level, 3, r.verdict.reasons)
        self.assertEqual(len(self.alerts), 1)

    def test_no_duplicate_alert_after_app_restart(self):
        STATE.phase = "open"
        self.cycle(2)
        self.assertEqual(len(self.alerts), 1)
        e2 = self.make_engine()           # same database = "app restarted"
        e2.run_cycle()
        e2.run_cycle()
        self.assertEqual(len(self.alerts), 1)

    def test_rearms_after_availability_disappears(self):
        STATE.phase = "open"
        self.cycle()
        self.assertEqual(len(self.alerts), 1)
        STATE.phase = "none"
        self.cycle(3)
        self.assertIn("rearmed", self.kinds())
        STATE.phase = "open"
        self.cycle()
        self.assertEqual(len(self.alerts), 2)


class TestReliability(Base):
    def test_server_errors_then_recovery(self):
        STATE.phase = "open"
        STATE.http_status = 500
        r = self.cycle()
        self.assertFalse(r.ok)
        self.assertEqual(r.error_kind, "http")
        self.assertEqual(self.alerts, [])
        self.assertEqual(self.engine.status()["consecutive_failures"], 1)
        self.cycle(2)
        self.assertTrue(any(e["data"].get("notify") for e in self.events if e["kind"] == "error"))
        STATE.http_status = 200
        r = self.cycle()
        self.assertTrue(r.ok)
        self.assertIn("recovered", self.kinds())
        self.assertEqual(self.engine.status()["consecutive_failures"], 0)
        self.assertEqual(len(self.alerts), 1)      # availability found after recovery

    def test_connection_failure_reports_offline_and_resumes(self):
        self.engine._paused = False
        self.settings.update(site_url="http://127.0.0.1:9/")   # nothing listens here
        r = self.cycle()
        self.assertFalse(r.ok)
        self.assertEqual(r.error_kind, "connection")
        self.assertEqual(self.engine.status()["state"], "offline")
        self.settings.update(site_url=self.server.url)
        r = self.cycle()
        self.assertTrue(r.ok)
        self.assertEqual(self.engine.status()["state"], "monitoring")

    def test_blocked_site_is_reported_not_bypassed(self):
        STATE.blocked = True
        STATE.phase = "open"
        before = len(STATE.hits)
        r = self.cycle()
        self.assertFalse(r.ok)
        self.assertEqual(r.error_kind, "blocked")
        self.assertEqual(self.engine.status()["state"], "blocked")
        self.assertEqual(self.alerts, [])
        self.assertEqual(len(STATE.hits) - before, 2)   # robots.txt + one page, no retries/evasion
        d = compute_delay(self.settings.get(), time.time(), 1, "blocked", 0)
        self.assertGreaterEqual(d, 600)

    def test_robots_txt_is_respected(self):
        STATE.robots = "User-agent: *\nDisallow: /\n"
        STATE.phase = "open"
        r = self.cycle()
        self.assertFalse(r.ok)
        self.assertEqual(r.error_kind, "robots")
        self.assertEqual(self.alerts, [])

    def test_successful_check_counter_and_history(self):
        self.cycle(3)
        st = self.engine.status()
        self.assertEqual(st["success_count"], 3)
        self.assertIsNotNone(st["last_success_ts"])
        self.assertGreater(len(self.db.recent_events()), 0)
        self.db.clear_history()
        self.assertEqual(self.db.recent_events(), [])


class TestThreadedEngine(Base):
    def test_start_pause_check_now_stop(self):
        STATE.phase = "open"
        self.engine.start()
        deadline = time.time() + 15
        while time.time() < deadline and not self.alerts:
            time.sleep(0.2)
        self.assertEqual(len(self.alerts), 1)
        self.engine.pause()
        self.assertTrue(self.engine.status()["paused"])
        n = self.engine.status()["success_count"]
        self.engine.check_now()
        deadline = time.time() + 15
        while time.time() < deadline and self.engine.status()["success_count"] == n:
            time.sleep(0.2)
        self.assertGreater(self.engine.status()["success_count"], n)
        self.assertEqual(len(self.alerts), 1)
        self.engine.stop(3)
        self.assertFalse(self.engine.thread_alive())

    def test_watchdog_restarts_dead_thread(self):
        self.engine.start()
        time.sleep(0.5)
        self.engine._stop.set()
        self.engine._wake.set()
        self.engine._thread.join(3)
        self.assertFalse(self.engine.thread_alive())
        self.engine._stop.clear()
        self.assertTrue(self.engine.ensure_alive())
        self.assertTrue(self.engine.thread_alive())


class TestScheduling(unittest.TestCase):
    def test_default_and_floor(self):
        s = Settings(interval_seconds=5).validate()
        self.assertEqual(s.interval_seconds, MIN_INTERVAL)
        self.assertGreaterEqual(compute_delay(s, time.time(), 0), MIN_INTERVAL)

    def test_adaptive_fast_window_never_below_floor(self):
        soon = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 1800))
        s = Settings(interval_seconds=600, adaptive_polling=True, expected_open_time=soon,
                     fast_interval_seconds=10).validate()
        self.assertEqual(compute_delay(s, time.time(), 0), MIN_INTERVAL)
        far = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 3 * 86400))
        s2 = Settings(interval_seconds=600, expected_open_time=far).validate()
        self.assertEqual(compute_delay(s2, time.time(), 0), 600)

    def test_backoff(self):
        s = Settings(interval_seconds=120).validate()
        self.assertEqual(compute_delay(s, time.time(), 1, "http"), 120)
        self.assertEqual(compute_delay(s, time.time(), 3, "http"), 480)
        self.assertLessEqual(compute_delay(s, time.time(), 20, "http"), 900)
        self.assertLessEqual(compute_delay(s, time.time(), 20, "connection"), 90)


if __name__ == "__main__":
    unittest.main(verbosity=2)
