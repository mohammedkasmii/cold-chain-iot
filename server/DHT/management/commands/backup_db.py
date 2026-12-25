"""python manage.py backup_db — verified copy of the SQLite database in server/backups/.

Uses SQLite's own backup, safe while the server is running (copying the file by hand is not).
The copy holds password hashes and tokens: only its owner (and administrators) can read it.
"""

import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def make_private(folder):
    if os.name != "nt":
        folder.chmod(0o700)
        return
    # Windows ignores chmod: drop every existing right, then allow this user, SYSTEM and the administrators.
    user = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, check=True).stdout
    accounts = [user.decode(errors="replace").strip().strip('"').split('","')[1], "S-1-5-18", "S-1-5-32-544"]
    grants = [f"*{sid}:(OI)(CI)F" for sid in accounts]
    subprocess.run(["icacls", folder, "/reset"], capture_output=True, check=True)
    subprocess.run(["icacls", folder, "/inheritance:r", "/grant:r", *grants], capture_output=True, check=True)


class Command(BaseCommand):
    help = "Sauvegarde vérifiée de la base SQLite."

    def handle(self, *args, **options):
        settings.BACKUP_DIR.mkdir(mode=0o700, exist_ok=True)
        try:
            make_private(settings.BACKUP_DIR)
        except (OSError, subprocess.CalledProcessError) as error:
            raise CommandError(f"Dossier non protégé, aucune copie écrite ({type(error).__name__}).")
        target = settings.BACKUP_DIR / f"db-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        try:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            raise CommandError(f"{target} existe déjà.")
        source = f"file:{settings.DATABASES['default']['NAME'].as_posix()}?mode=ro"
        with closing(sqlite3.connect(source, uri=True)) as db, closing(sqlite3.connect(target)) as copy:
            db.backup(copy)
            result = copy.execute("pragma integrity_check").fetchone()[0]
        if result != "ok":
            raise CommandError(f"Copie invalide : {result}")
        self.stdout.write(f"Sauvegarde vérifiée : {target}")
