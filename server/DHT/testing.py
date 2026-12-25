"""Shared test helpers. No alert channel is ever contacted: dispatch() is replaced."""

import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection, connections
from django.test import TransactionTestCase, override_settings

from .models import Operateur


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
