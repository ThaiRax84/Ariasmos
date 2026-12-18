from django.core.management.base import BaseCommand

from nucleo import marca
from proyecto.version import actual


class Command(BaseCommand):
    @property
    def help(self):
        return f"Muestra la versión instalada de {marca.NOMBRE}"

    def handle(self, *args, **opciones):
        self.stdout.write(f"{marca.NOMBRE} {actual()}")
