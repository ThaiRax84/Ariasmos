from django.core.management.base import BaseCommand, CommandError

from emision.management.commands.peek import buscar
from replica import servicios


class Command(BaseCommand):
    help = "Borra el enlace cifrado de un negocio y todo lo que Central guarda de él"

    def add_arguments(self, parser):
        parser.add_argument("negocio", help="Nombre o identificador del negocio")
        parser.add_argument(
            "--confirmar",
            action="store_true",
            help="Borra de verdad; sin esto solo muestra lo que se borraría",
        )

    def handle(self, *args, **opciones):
        negocio = buscar(opciones["negocio"])
        enlace = servicios.enlace_de(negocio)
        if enlace is None:
            raise CommandError("Ese negocio no tiene enlace.")
        if not opciones["confirmar"]:
            self.stdout.write(servicios.descripcion(enlace))
            raise CommandError(
                "No se borró nada. Para borrarlo, repite con --confirmar."
            )
        servicios.borrar(enlace)
        self.stdout.write(f"Listo: se borró el enlace de {negocio.nombre}.")
