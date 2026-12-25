"""Phase 6: production settings, login attempts, backup."""

import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .models import Dht11, Incident
from .testing import NoNotifications

GOOD = {
    "DJANGO_SECRET_KEY": "aB3xK9mQ2w" * 6, "DJANGO_DEBUG": "False", "DJANGO_ALLOWED_HOSTS": "coldchain.example",
    "DEVICE_API_KEY": "d" * 32, "DJANGO_HTTPS": "True", "ALERT_EMAIL_RECIPIENTS": "", "GMAIL_USER": "", "PYTHONDONTWRITEBYTECODE": "1",
}


class ProductionSettingsTests(SimpleTestCase):
    """Each case loads the real settings in a new process."""

    def run_django(self, *command, **changes):
        # Without a command, only the settings are loaded (much faster).
        arguments = ["manage.py", *command] if command else ["-c", "import projet.settings"]
        return subprocess.run(
            [sys.executable, *arguments], cwd=settings.BASE_DIR, env={**os.environ, **GOOD, **changes},
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def test_deployment_check_is_clean(self):
        result = self.run_django("check", "--deploy", "--fail-level", "WARNING")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsafe_configurations_refuse_to_start(self):
        for name, value in (("DJANGO_ALLOWED_HOSTS", "*"), ("DEVICE_API_KEY", ""), ("DEVICE_API_KEY", "short"),
                            ("DJANGO_SECRET_KEY", "change-me"), ("DJANGO_HTTPS", "true"),
                            ("DJANGO_DEBUG", "1"), ("NOTIFICATIONS_ENABLED", "no"),
                            ("DJANGO_ALLOWED_HOSTS", ".pythonanywhere.com"), ("MQTT_TLS", "yes"),
                            ("MQTT_HOST", "broker.example")):
            with self.subTest(name, value=value):
                result = self.run_django(**{name: value})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)

    def test_database_folder_can_be_private(self):
        """SQLite puts its journal beside the database, so both take the rights of this folder."""
        with tempfile.TemporaryDirectory() as folder:
            result = self.run_django("shell", "-v0", "-c",
                                     "from django.conf import settings as s; print(s.DATABASES['default']['NAME'], s.DEMO_DATABASE)",
                                     DJANGO_DATA_DIR=folder, DJANGO_DB_PATH="")
        self.assertIn(f"{Path(folder) / 'db.sqlite3'} False", result.stdout)

    def test_development_needs_none_of_this(self):
        result = self.run_django(DJANGO_DEBUG="True", DEVICE_API_KEY="", DJANGO_ALLOWED_HOSTS="*",
                                 DJANGO_SECRET_KEY="change-me")
        self.assertEqual(result.returncode, 0, result.stderr)


class LoginAttemptTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        User.objects.create_superuser("root", password="right-password")

    def login(self, password, url="login", username="root"):
        response = self.client.post(reverse(url), {"username": username, "password": password})
        return response.status_code == 302

    def test_blocked_after_ten_failures_even_with_the_right_password(self):
        for _ in range(10):
            self.assertFalse(self.login("wrong"))
        self.assertFalse(self.login("right-password"))
        self.assertFalse(self.login("right-password", "admin:login"))  # same limit for the admin
        self.assertFalse(self.login("right-password", username="ROOT"))
        cache.clear()  # the delay has passed
        self.assertTrue(self.login("right-password"))

    def test_success_resets_the_count(self):
        for _ in range(9):
            self.login("wrong")
        self.assertTrue(self.login("right-password"))
        self.client.logout()
        for _ in range(9):
            self.login("wrong")
        self.assertTrue(self.login("right-password"))


class BackupTests(SimpleTestCase):
    def test_backup_is_a_complete_readable_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "db.sqlite3"
            db = sqlite3.connect(source)
            db.execute("pragma journal_mode=wal")
            db.execute("create table t(x)")
            db.execute("insert into t values (42)")
            db.commit()  # still open: the copy must not miss the journal
            with override_settings(DATABASES={"default": {"NAME": source}}, BACKUP_DIR=Path(folder) / "backups"):
                call_command("backup_db", stdout=open(os.devnull, "w"))
            db.close()
            [copy] = (Path(folder) / "backups").iterdir()
            check = sqlite3.connect(copy)
            self.assertEqual(check.execute("select x from t").fetchall(), [(42,)])
            check.close()

    def backup(self, folder):
        source = Path(folder) / "db.sqlite3"
        if not source.exists():
            db = sqlite3.connect(source)
            db.execute("create table t (x)")
            db.commit()
            db.close()
        with override_settings(DATABASES={"default": {"NAME": source}}, BACKUP_DIR=Path(folder) / "backups"):
            call_command("backup_db", stdout=open(os.devnull, "w"))
        [copy] = (Path(folder) / "backups").glob("db-*.sqlite3")
        return copy

    def assertPrivate(self, copy):
        if os.name == "nt":
            owner = subprocess.run(["whoami", "/user"], capture_output=True, check=True).stdout.decode(errors="replace").split()[-1]
            for path in (copy.parent, copy):
                saved = copy.parent.parent / "rights"
                subprocess.run(["icacls", path, "/save", saved], capture_output=True, check=True)
                accounts = set(re.findall(r";([^;)]+)\)", saved.read_text("utf-16-le")))
                self.assertIn(owner, accounts)
                self.assertLessEqual(accounts, {owner, "OW", "SY", "BA"})  # owner, SYSTEM, administrators
        else:
            self.assertEqual([oct(path.stat().st_mode & 0o777) for path in (copy.parent, copy)], ["0o700", "0o600"])

    def test_backup_is_readable_by_its_owner_only(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertPrivate(self.backup(folder))

    def test_existing_backup_folder_becomes_private(self):
        with tempfile.TemporaryDirectory() as folder:
            backups = Path(folder) / "backups"
            backups.mkdir()
            if os.name == "nt":
                for path in (folder, backups):  # inherited, then given on the folder itself
                    subprocess.run(["icacls", path, "/grant", "*S-1-5-32-545:(OI)(CI)R"], capture_output=True, check=True)
            else:
                backups.chmod(0o755)
            self.assertPrivate(self.backup(folder))

    def test_existing_backup_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder, patch("DHT.management.commands.backup_db.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 25)
            copy = self.backup(folder)
            copy.write_bytes(b"first")
            with self.assertRaises(CommandError):
                self.backup(folder)
            self.assertEqual(copy.read_bytes(), b"first")


class DemoSequenceTests(NoNotifications, TestCase):
    def run_demo(self):
        call_command("demo_sequence", pause=0, stdout=open(os.devnull, "w"))

    @override_settings(DEMO_DATABASE=False)
    def test_refused_on_the_real_database(self):
        with self.assertRaises(CommandError):
            self.run_demo()
        self.assertFalse(Dht11.objects.exists())

    @override_settings(DEMO_DATABASE=True)
    def test_professor_sequence(self):
        self.run_demo()
        second, first = Incident.objects.all()
        self.assertEqual((first.en_cours, first.temperature_min, first.temperature_max), (False, 1, 11))
        self.assertTrue(second.en_cours)
        self.dispatch.assert_not_called()
