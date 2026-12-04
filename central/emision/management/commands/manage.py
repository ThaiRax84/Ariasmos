from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from emision import control, servicios

from .peek import buscar, pago

OPCIONES = {
    "cupo": "Cuántos equipos puede tener con licencia",
    "nombre": "Nombre nuevo del negocio",
    "contacto": "Quién lo atiende",
    "plan": "Plan del negocio",
    "equipos": "Cuántas computadoras puede usar en total",
}


class Command(BaseCommand):
    help = "Cambia datos de un negocio ya dado de alta: --cupo, --nombre, --contacto, --plan, --equipos (uno o varios)"

    def add_arguments(self, parser):
        parser.add_argument(
            "negocio",
            help="Nombre del negocio (o parte de él), su identificador o last_id",
        )
        for campo, ayuda in OPCIONES.items():
            parser.add_argument(f"--{campo}", help=ayuda)

    def handle(self, *args, **opciones):
        cambios = {c: opciones[c] for c in OPCIONES if opciones[c] is not None}
        if not cambios:
            raise CommandError(
                "Di qué cambiar: --cupo, --nombre, --contacto, --plan o --equipos. Para solo ver, usa peek."
            )
        negocio = buscar(opciones["negocio"])
        try:
            with transaction.atomic():
                hechos = [
                    (campo, *servicios.editar_negocio(negocio, campo, valor))
                    for campo, valor in cambios.items()
                ]
        except ValueError as error:
            raise CommandError(f"{error} No se cambió nada.")
        nombre_antes = negocio.nombre
        negocio.refresh_from_db()
        control.regenerar()
        for campo, antes, despues in hechos:
            self.stdout.write(
                f"Listo: {campo} de {nombre_antes}: {antes or '(vacío)'} → {despues or '(vacío)'}."
            )
        if "cupo" in cambios:
            self.stdout.write(f"Ahora: {pago(negocio)}")
        if "plan" in cambios:
            self.stdout.write(
                "Su programa recibe el plan nuevo en su siguiente renovación."
            )
        if "equipos" in cambios:
            self.stdout.write(
                "Su programa recibe el cambio en su siguiente renovación."
            )
