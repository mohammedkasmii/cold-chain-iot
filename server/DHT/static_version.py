from pathlib import Path

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


class VersionedStaticFilesStorage(StaticFilesStorage):
    """Development: ?v=<modification time>, so browsers fetch a file again as soon as it changes.

    In production, WhiteNoise's manifest storage does the same with hashed names.
    """

    def url(self, name):
        path = finders.find(name) if name else None
        if not path:
            return super().url(name)
        return f"{super().url(name)}?v={int(Path(path).stat().st_mtime)}"
