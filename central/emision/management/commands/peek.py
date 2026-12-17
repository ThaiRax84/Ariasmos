from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from emision import control, reloj
from emision.models import Instalacion, Negocio
from replica import servicios as replica

from ._negocio import ULTIMO, ultimo_negocio

QUE = ("todo", "id", "llave", "licencia", "pago", "huella", "enlace")
TODOS = "todos"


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


def estado_del_codigo(negocio):
    registro = control.ultimo_codigo(negocio)
    texto = control.texto_del_codigo(registro)
    if registro is None:
        return texto
    if registro.usado:
        return f"{texto} (usado el {_fecha(registro.usado)})"
    if registro.vence < reloj.ahora():
        return f"{texto} (vencido el {_fecha(registro.vence)})"
    return f"{texto} (sin usar, vence el {_fecha(registro.vence)})"


def pago(negocio):
    pagado = (
        f"pagado hasta {_fecha(negocio.pagado_hasta)}"
        if negocio.pagado_hasta
        else "sin pago registrado"
    )
    en_uso = Instalacion.objects.filter(negocio=negocio, revocada=False).count()
    cancelado = " | NEGOCIO CANCELADO" if negocio.revocado else ""
    return (
        f"{pagado} | equipos {en_uso} de {negocio.instalaciones_permitidas}"
        f" | computadoras hasta {negocio.equipos_permitidos}{cancelado}"
    )


def equipos(negocio):
    return [
        f"{negocio.nombre} | {i.huella} | {'activada' if i.activada else 'sin activar'} | "
        f"{'CANCELADA' if i.revocada else 'en uso'} | renovó {i.ultima_renovacion or 'nunca'}"
        for i in Instalacion.objects.filter(negocio=negocio).order_by(
            "ultima_renovacion"
        )
    ]


def partes_de(negocio, publica):
    return {
        "id": [str(negocio.pk)],
        "llave": [publica],
        "licencia": [estado_del_codigo(negocio)],
        "pago": [pago(negocio)],
        "huella": equipos(negocio) or ["Ningún equipo se ha activado todavía."],
        "enlace": [replica.descripcion(replica.enlace_de(negocio))],
    }


def ficha(negocio, partes):
    return [
        negocio.nombre,
        f"ID: {partes['id'][0]}",
        f"llave_pública: {partes['llave'][0]}",
        f"licencia: {partes['licencia'][0]}",
        f"pago: {partes['pago'][0]}",
        "Equipos:",
        *partes["huella"],
        *([] if partes["enlace"] == [replica.SIN_ENLACE] else partes["enlace"]),
    ]


def de_uno(negocio, publica, que):
    partes = partes_de(negocio, publica)
    return ficha(negocio, partes) if que == "todo" else partes[que]


def de_todos(publica, que):
    negocios = list(Negocio.objects.order_by("nombre"))
    if not negocios:
        return ["Todavía no hay negocios dados de alta."]
    if que == "llave":
        return [publica]
    if que == "huella":
        lineas = [linea for negocio in negocios for linea in equipos(negocio)]
        return lineas or ["Ningún equipo se ha activado todavía."]
    if que == "todo":
        bloques = [ficha(n, partes_de(n, publica)) for n in negocios]
        return [linea for bloque in bloques for linea in [*bloque, ""]][:-1]
    return [f"{n.nombre}: {partes_de(n, publica)[que][0]}" for n in negocios]


class Command(BaseCommand):
    help = "Muestra los datos de un negocio: identificador, llave pública, último código, pago y equipos"

    def add_arguments(self, parser):
        parser.add_argument(
            "negocio",
            help=f"Nombre del negocio (o parte de él), su identificador, {ULTIMO}, o {TODOS} para todos los negocios",
        )
        parser.add_argument(
            "que",
            nargs="?",
            default="todo",
            choices=QUE,
            help="Qué mostrar; sin esto, todo",
        )

    def handle(self, *args, **opciones):
        publica = control.publica()
        que = opciones["que"]
        if opciones["negocio"] == TODOS:
            lineas = de_todos(publica, que)
        else:
            lineas = de_uno(buscar(opciones["negocio"]), publica, que)
        self.stdout.write("\n".join(lineas))
