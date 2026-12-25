"""python manage.py demo_sequence — plays the TP final sequence for a presentation.

Refuses to run on the real database. PowerShell, in every terminal used for the demonstration:

    $env:DJANGO_DB_PATH = "demo.sqlite3"
"""

import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from DHT.services import enregistrer_mesure

SEQUENCE = (5, 9, 11, 1, 6, 2, 8, 9)


class Command(BaseCommand):
    help = "Joue la séquence de démonstration 5, 9, 11, 1, 6, 2, 8, 9 °C dans une base de démonstration."

    def add_arguments(self, parser):
        parser.add_argument("--pause", type=float, default=8, help="secondes entre deux mesures")
        parser.add_argument("valeurs", nargs="*", type=float, help="autres températures à jouer")

    def handle(self, *args, **options):
        if not settings.DEMO_DATABASE:
            raise CommandError("Base réelle : définissez DJANGO_DB_PATH (ex. demo.sqlite3) avant la démonstration.")
        for i, temperature in enumerate(options["valeurs"] or SEQUENCE):
            if i:
                time.sleep(options["pause"])
            enregistrer_mesure(temperature, 65)
            self.stdout.write(f"{temperature} °C enregistrée")
