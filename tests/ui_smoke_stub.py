"""Developer smoke test: runs the whole UI/controller wiring against a *fake* PySide6.

This does NOT prove the visuals - it only catches typos, wrong wiring and crashes in our own code
on machines where PySide6 cannot be installed. Real Qt behaviour must be verified on Windows.
"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))


class _Meta(type):
    def __getattr__(cls, n):
        if n.startswith("__"):
            raise AttributeError(n)
        return _Stub()


class _Stub(metaclass=_Meta):
    def __init__(self, *a, **k): pass
    def __getattr__(self, n):
        if n.startswith("__"):
            raise AttributeError(n)
        return _Stub()
    def __call__(self, *a, **k): return _Stub()
    def __or__(self, o): return _Stub()
    __ror__ = __and__ = __or__
    def __iter__(self): return iter(())
    def __int__(self): return 1
    def __lt__(self, o): return False
    __gt__ = __le__ = __ge__ = __lt__
    def __eq__(self, o): return False
    def __hash__(self): return 1


class _Bound:
    def __init__(self): self.cbs = []
    def connect(self, f): self.cbs.append(f.emit if isinstance(f, _Bound) else f)
    def emit(self, *a):
        for cb in list(self.cbs):
            cb(*a)


class Signal:
    def __init__(self, *t): pass
    def __set_name__(self, o, n): self.n = n
    def __get__(self, inst, owner):
        if inst is None:
            return self
        return inst.__dict__.setdefault("_sigs", {}).setdefault(self.n, _Bound())


class _Mod(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name == "Signal":
            return Signal
        cls = _Meta(name, (_Stub,), {})
        setattr(self, name, cls)
        return cls


for m in ("PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"):
    sys.modules[m] = _Mod(m)

os.environ["SCTW_DATA_DIR"] = tempfile.mkdtemp()

from sim_server import STATE, SimServer  # noqa: E402

srv = SimServer(); srv.start()
STATE.phase = "none"

from sctw import app as appmod  # noqa: E402
from sctw.settings import SettingsManager  # noqa: E402
from sctw.paths import settings_file  # noqa: E402

SettingsManager(settings_file()).update(site_url=srv.url, auto_start_monitoring=True)
ctl = appmod.AppController(appmod._Stub() if hasattr(appmod, "_Stub") else sys.modules["PySide6.QtWidgets"].QApplication())
ctl.engine.request_gap = 0

# 1) real monitoring thread feeds the window
time.sleep(2.0)
st = ctl.engine.status()
assert st["success_count"] >= 1, st
# 2) release happens -> alert flows through bridge to window + notifier
STATE.phase = "open"
ctl.engine.check_now()
for _ in range(50):
    if ctl._last_alert_url:
        break
    time.sleep(0.2)
assert ctl._last_alert_url, "alert never reached the controller"
print("alert url:", ctl._last_alert_url)
# 3) exercise remaining UI code paths
ctl.window.set_status(ctl.engine.status())
ctl.window.load_history(ctl.db.recent_events(100))
ctl.test_alert()
ctl.open_settings()
ctl._clear_history()
ctl._run_diag(ctl.settings.get().__dict__)
time.sleep(4)
ctl._watch()
ctl.quit()
print("UI wiring smoke test OK; events recorded:", len(ctl.window._events))
srv.stop()
