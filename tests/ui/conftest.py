import gc
import signal
import threading

import pytest

tk = pytest.importorskip("tkinter")

from src import __main__ as program
from src.services import log_service
from src.services.config_service import ConfigService
from src.ui.app_window import AppWindow
from src.ui.review_window import ReviewWindow
from tests.ui.person import TIMEOUT, Person


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Start the whole program, as run.py does. Call it again to restart it."""
    gc.collect()  # windows of earlier tests must be freed on this thread
    try:
        tk.Tk().destroy()
    except tk.TclError:
        pytest.skip("no display")
    home = tmp_path / "program"
    home.mkdir()
    monkeypatch.setattr(program, "ConfigService", lambda: ConfigService(home / "config.json"))
    monkeypatch.setattr(log_service, "_base_dir", lambda: home)
    earlier_threads = set(threading.enumerate())
    interrupt = signal.getsignal(signal.SIGINT)
    people = []

    def run():
        started = []
        with monkeypatch.context() as patch:
            patch.setattr(AppWindow, "mainloop", lambda app: started.append(app))
            program.main()
        people.append(Person(started[0], monkeypatch))
        return people[-1]

    yield run
    signal.signal(signal.SIGINT, interrupt)
    for person in people:
        if person.app.children:
            for window in person.app.winfo_children():
                if isinstance(window, ReviewWindow):
                    window._close()
            person.app.destroy()
    # A thread that outlives its window would free it, which crashes Tk.
    for thread in set(threading.enumerate()) - earlier_threads:
        thread.join(TIMEOUT)
    person = window = None
    people.clear()
    gc.collect()


@pytest.fixture
def person(start):
    return start()
