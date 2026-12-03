from django.core.management.base import BaseCommand, CommandError

from emision import control, servicios

from .peek import buscar, pago


class Command(BaseCommand):
    help = "Cambia un dato de un negocio ya dado de alta: cupo, nombre, contacto o plan"

    def add_arguments(self, parser):
        parser.add_argument(
            "negocio",
            help="Nombre del negocio (o parte de él), su identificador o last_id",
        )
        parser.add_argument(
            "campo", choices=tuple(servicios.CAMPOS_EDITABLES), help="Qué cambiar"
        )
        parser.add_argument("valor", help="El valor nuevo")

    def handle(self, *args, **opciones):
        negocio = buscar(opciones["negocio"])
        campo = opciones["campo"]
        try:
            antes, despues = servicios.editar_negocio(negocio, campo, opciones["valor"])
        except ValueError as error:
            raise CommandError(str(error))
        negocio.refresh_from_db()
        control.regenerar()
        self.stdout.write(
            f"Listo: {campo} de {negocio.nombre}: {antes or '(vacío)'} → {despues or '(vacío)'}."
        )
        if campo == "cupo":
            self.stdout.write(f"Ahora: {pago(negocio)}")
        if campo == "plan":
            self.stdout.write(
                "Su programa recibe el plan nuevo en su siguiente renovación."
            )
