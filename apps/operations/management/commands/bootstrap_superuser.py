import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction


class Command(BaseCommand):
    help = "Create the configured Django superuser only when no superuser exists."

    def handle(self, *args, **options):
        user_model = get_user_model()
        manager = user_model._default_manager

        if manager.filter(is_superuser=True).exists():
            self.stdout.write("Django-Superuser ist bereits vorhanden; Erstellung übersprungen.")
            return

        username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "").strip()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        if not username or not password:
            raise CommandError(
                "Es existiert noch kein Django-Superuser. Setze für den ersten Containerstart "
                "DJANGO_SUPERUSER_USERNAME und DJANGO_SUPERUSER_PASSWORD."
            )

        create_kwargs = {user_model.USERNAME_FIELD: username, "password": password}
        email_field = getattr(user_model, "EMAIL_FIELD", None)
        if email_field and email_field != user_model.USERNAME_FIELD:
            create_kwargs[email_field] = ""

        try:
            with transaction.atomic():
                if manager.filter(is_superuser=True).exists():
                    self.stdout.write("Django-Superuser ist bereits vorhanden; Erstellung übersprungen.")
                    return
                manager.create_superuser(**create_kwargs)
        except IntegrityError as exc:
            if manager.filter(is_superuser=True).exists():
                self.stdout.write("Django-Superuser ist bereits vorhanden; Erstellung übersprungen.")
                return
            raise CommandError(
                "Der konfigurierte Superuser konnte nicht angelegt werden. Prüfe, ob der Username "
                "bereits für ein normales Benutzerkonto verwendet wird."
            ) from exc

        self.stdout.write(self.style.SUCCESS(f"Django-Superuser „{username}“ wurde ohne E-Mail angelegt."))
