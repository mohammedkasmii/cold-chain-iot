"""python manage.py backup_db — verified copy of the SQLite database in server/backups/.

Uses SQLite's own backup, safe while the server is running (copying the file by hand is not).
"""

import sqlite3
from contextlib import closing
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Sauvegarde vérifiée de la base SQLite."

    def handle(self, *args, **options):
        settings.BACKUP_DIR.mkdir(exist_ok=True)
        target = settings.BACKUP_DIR / f"db-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        if target.exists():
            raise CommandError(f"{target} existe déjà.")
        source = f"file:{settings.DATABASES['default']['NAME'].as_posix()}?mode=ro"
        with closing(sqlite3.connect(source, uri=True)) as db, closing(sqlite3.connect(target)) as copy:
            db.backup(copy)
            result = copy.execute("pragma integrity_check").fetchone()[0]
        if result != "ok":
            raise CommandError(f"Copie invalide : {result}")
        self.stdout.write(f"Sauvegarde vérifiée : {target}")
