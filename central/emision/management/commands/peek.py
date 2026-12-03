import base64

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from emision import control, llave, reloj, servicios
from emision.models import CodigoActivacion, Instalacion, Negocio

from ._negocio import ULTIMO, ultimo_negocio

QUE = ("todo", "id", "llave", "licencia", "pago", "huella")


def _por_id(texto):
    try:
        return Negocio.objects.filter(pk=texto).first()
    except ValidationError:
        return None


def buscar(texto):
    if texto == ULTIMO:
        return ultimo_negocio()
    candidatos = list(Negocio.objects.filter(nombre__iexact=texto)) or list(
        Negocio.objects.filter(nombre__icontains=texto).order_by("nombre")
    )
    if len(candidatos) == 1:
        return candidatos[0]
    if len(candidatos) > 1:
        nombres = ", ".join(n.nombre for n in candidatos)
        raise CommandError(
            f"Hay varios negocios con ese nombre: {nombres}. Escribe el nombre completo o su identificador."
        )
    negocio = _por_id(texto)
    if negocio is None:
        raise CommandError(
            "No hay ningún negocio con ese nombre ni con ese identificador. Usa el comando negocios para ver la lista."
        )
    return negocio


def _fecha(momento):
    return momento.strftime("%d/%m/%Y")


def estado_del_codigo(codigo):
    if codigo is None:
        return "sin anotar"
    guardado = CodigoActivacion.objects.filter(
        resumen=servicios.resumen_de(codigo)
    ).first()
    if guardado is None:
        return f"{codigo} (Central no lo conoce)"
    if guardado.usado:
        return f"{codigo} (usado el {_fecha(guardado.usado)})"
    if guardado.vence < reloj.ahora():
        return f"{codigo} (vencido el {_fecha(guardado.vence)})"
    return f"{codigo} (sin usar, vence el {_fecha(guardado.vence)})"


def pago(negocio):
    pagado = (
        f"pagado hasta {_fecha(negocio.pagado_hasta)}"
        if negocio.pagado_hasta
        else "sin pago registrado"
    )
    en_uso = Instalacion.objects.filter(negocio=negocio, revocada=False).count()
    cancelado = " | NEGOCIO CANCELADO" if negocio.revocado else ""
    return (
        f"{pagado} | equipos {en_uso} de {negocio.instalaciones_permitidas}{cancelado}"
    )


def equipos(negocio):
    return [
        f"{negocio.nombre} | {i.huella} | {'activada' if i.activada else 'sin activar'} | "
        f"{'CANCELADA' if i.revocada else 'en uso'} | renovó {i.ultima_renovacion or 'nunca'}"
        for i in Instalacion.objects.filter(negocio=negocio).order_by(
            "ultima_renovacion"
        )
    ]


class Command(BaseCommand):
    help = "Muestra los datos de un negocio: identificador, llave pública, último código, pago y equipos"

    def add_arguments(self, parser):
        parser.add_argument(
            "negocio",
            help=f"Nombre del negocio (o parte de él), su identificador o {ULTIMO}",
        )
        parser.add_argument(
            "que",
            nargs="?",
            default="todo",
            choices=QUE,
            help="Qué mostrar; sin esto, todo",
        )

    def handle(self, *args, **opciones):
        negocio = buscar(opciones["negocio"])
        publica = base64.b64encode(llave.publica()).decode("ascii")
        lineas = equipos(negocio)
        partes = {
            "id": [str(negocio.pk)],
            "llave": [publica],
            "licencia": [estado_del_codigo(control.codigo_anotado(negocio))],
            "pago": [pago(negocio)],
            "huella": lineas or ["Ningún equipo se ha activado todavía."],
        }
        que = opciones["que"]
        if que != "todo":
            self.stdout.write("\n".join(partes[que]))
            return
        self.stdout.write(
            "\n".join(
                [
                    negocio.nombre,
                    f"ID: {partes['id'][0]}",
                    f"llave_pública: {publica}",
                    f"licencia: {partes['licencia'][0]}",
                    f"pago: {partes['pago'][0]}",
                    "Equipos:",
                    *partes["huella"],
                ]
            )
        )
