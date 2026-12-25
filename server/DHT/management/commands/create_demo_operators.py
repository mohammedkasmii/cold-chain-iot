"""python manage.py create_demo_operators — create the three demonstration accounts of the TP.

Safe to run again: an existing user, password or profile is never changed.
"""

import secrets

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from DHT.models import Operateur

ACCOUNTS = [("tech", Operateur.Role.TECH), ("manager", Operateur.Role.MANAGER), ("ceo", Operateur.Role.CEO)]


class Command(BaseCommand):
    help = "Crée les comptes tech, manager et ceo avec un mot de passe aléatoire affiché une seule fois."

    def handle(self, *args, **options):
        for username, role in ACCOUNTS:
            if Operateur.objects.filter(role=role).exists():
                self.stdout.write(f"{role} : profil déjà attribué, rien n'est modifié")
                continue
            if User.objects.filter(username=username).exists():
                self.stdout.write(
                    f"{username} : ce compte existe déjà, rien n'est modifié (créer son profil dans /admin/)")
                continue
            password = secrets.token_urlsafe(12)
            with transaction.atomic():
                user = User.objects.create_user(username, password=password, first_name=f"Démo {username}")
                Operateur.objects.create(user=user, role=role, telephone="à renseigner")
            self.stdout.write(f"{username} ({role.label}) : mot de passe {password}")
        self.stdout.write("Mot de passe oublié : python manage.py changepassword NOM")
