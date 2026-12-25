"""Shared test helpers, and the runner that keeps every test run inside this computer."""

import os
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection, connections
from django.test import TransactionTestCase, override_settings
from django.test.runner import DiscoverRunner

from .models import Operateur


_attempts = []  # hosts a test tried to reach
_connect, _connect_ex, _getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


def _check(host):
    host = host.decode() if isinstance(host, bytes) else host
    if host and host not in ("localhost", "::1") and not host.startswith("127."):
        _attempts.append(host)
        raise ConnectionRefusedError(f"Test: connexion externe refusée ({host})")


def _guarded(original):
    def connect(sock, address):
        if isinstance(address, tuple):  # otherwise a local socket file
            _check(address[0])
        return original(sock, address)
    return connect


def _guarded_getaddrinfo(host, *args, **kwargs):
    _check(host)
    return _getaddrinfo(host, *args, **kwargs)


@contextmanager
def expected_attempts():
    """For the tests of the guard itself: these attempts do not fail the run."""
    before = len(_attempts)
    seen = []
    try:
        yield seen
    finally:
        seen += _attempts[before:]
        del _attempts[before:]


class IsolatedRunner(DiscoverRunner):
    """No real message, whatever server/.env contains: credentials removed, external connections refused.

    A refused connection may be swallowed by the code under test, so any attempt also fails the run.
    """

    NO_CREDENTIALS = {
        "NOTIFICATIONS_ENABLED": False, "ALERT_EMAIL_RECIPIENTS": [], "TELEGRAM_TOKEN": "", "TELEGRAM_CHAT_ID": "",
        "NTFY_TOPIC": "", "CALLMEBOT_TELEGRAM_USER": "", "GMAIL_USER": "",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.parallel = 1  # other processes would start without the guard

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        # Never undone: a thread left by a test must not get out either.
        socket.socket.connect, socket.socket.connect_ex = _guarded(_connect), _guarded(_connect_ex)
        socket.getaddrinfo = _guarded_getaddrinfo
        override_settings(**self.NO_CREDENTIALS).enable()
        for name, value in self.NO_CREDENTIALS.items():  # commands started by the tests
            os.environ[name] = "False" if value is False else ""
        os.environ["GMAIL_APP_PASSWORD"] = ""

    def suite_result(self, suite, result, **kwargs):
        if _attempts:
            self.log(f"ÉCHEC : connexions externes tentées par les tests : {sorted(set(_attempts))}")
        return super().suite_result(suite, result, **kwargs) + len(_attempts)


class NoNotifications:
    """Replace the only function that talks to the outside world."""

    def setUp(self):
        super().setUp()
        cache.clear()
        patcher = patch("DHT.alerts.dispatch")
        self.dispatch = patcher.start()
        self.addCleanup(patcher.stop)
        synchronous = override_settings(ALERTS_ASYNC=False)
        synchronous.enable()
        self.addCleanup(synchronous.disable)


def make_operator(role, username=None, password=None):
    user = User.objects.create_user(username or role.lower(), password=password, first_name=role.title())
    return Operateur.objects.create(user=user, role=role, telephone="0600000000")


class FileDatabaseTestCase(NoNotifications, TransactionTestCase):
    """Real SQLite file (the default in-memory test database has different locking)."""

    def setUp(self):
        super().setUp()
        if connection.vendor != "sqlite":
            self.skipTest("SQLite locking test")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # New threads open their own connection, to this file; the main thread keeps the test database.
        name = patch.dict(connections.settings["default"], NAME=str(Path(folder.name) / "concurrent.sqlite3"))
        name.start()
        self.addCleanup(name.stop)
        self.in_thread(lambda: call_command("migrate", verbosity=0))

    def in_thread(self, *jobs):
        """Run the jobs at the same time, each with its own database connection."""
        def run(job):
            try:
                return job()
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max(1, len(jobs))) as pool:
            return [future.result() for future in [pool.submit(run, job) for job in jobs]]

    def together(self, jobs):
        """Like in_thread, but every job starts at the same instant."""
        barrier = Barrier(len(jobs))

        def synchronised(job):
            def run():
                barrier.wait(timeout=10)
                return job()
            return run

        return self.in_thread(*map(synchronised, jobs))
