from django.core.management.base import BaseCommand

from emision import ajustes, control, servicios

from ._negocio import ULTIMO, negocio_de, ultimo_negocio


class Command(BaseCommand):
    help = "Saca un código de activación nuevo para un negocio"

    def add_arguments(self, parser):
        parser.add_argument(
            "negocio",
            help=f"Identificador del negocio, o {ULTIMO} para el último dado de alta en las últimas 24 horas",
        )

    def handle(self, *args, **opciones):
        negocio = (
            ultimo_negocio()
            if opciones["negocio"] == ULTIMO
            else negocio_de(opciones["negocio"])
        )
        codigo = servicios.crear_codigo(negocio)
        self.stdout.write(f"Código de activación para {negocio.nombre}: {codigo}")
        self.stdout.write(
            f"Sirve una sola vez y vence en {ajustes.valor('dias_codigo')} días. Anótalo ahora: no se vuelve a mostrar."
        )
        self.stdout.write(f"Quedó anotado en {control.anotar(negocio, codigo)}")
