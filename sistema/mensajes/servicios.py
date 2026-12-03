import base64

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from auditoria.servicios import registrar
from cobros import libro, recibo_imagen
from cobros.models import Cargo
from configuracion.models import Negocio, Parametro, parametro, zona_negocio
from cuentas.permisos import ve_ingresos
from nucleo import telefono
from rezagos.calculo import con_efectivo
from titulares import contactos
from titulares.views import CAPTURA

from . import enlace, imagenes, texto, variables
from .models import Envio, PlantillaMensaje

CLAVE_DEL_RECIBO = "recibo"
CON_REVERSION = "Ese pago fue cancelado: no se manda su recibo por WhatsApp."
SIN_PLANTILLA = "Falta el mensaje del recibo. Un administrador puede escribirlo en «Mensajes por WhatsApp»."
SIN_ENVIO_DEL_AVISO = "Ese recordatorio ya no corresponde a ninguna deuda."
FALTAS = {
    "telefono": "No hay un teléfono en el contacto principal. Agrégalo en su ficha.",
    "baja": "Esa persona pidió no recibir mensajes por WhatsApp.",
    "consentimiento": "Esa persona todavía no aceptó recibir mensajes por WhatsApp. Marca la casilla en su ficha cuando lo acepte.",
}


class NoSePuedeEnviar(ValueError):
    def __init__(self, motivo, ficha="", pedir_permiso=False):
        super().__init__(motivo)
        self.ficha = ficha
        self.pedir_permiso = pedir_permiso


def lector_de_telefonos():
    campos = [c for c in contactos.campos_activos() if c.tipo == c.TELEFONO]
    prefijo = str(parametro("prefijo_pais_telefono"))
    digitos = parametro("digitos_telefono_nacional")

    def telefono_de(contacto):
        for campo in campos:
            if contacto.valor(campo):
                try:
                    return "+" + telefono.normalizar(
                        contacto.valor(campo), prefijo, digitos
                    )
                except telefono.TelefonoInvalido:
                    return ""
        return ""

    return telefono_de


def falta_de(contacto, numero):
    if not numero:
        return "telefono"
    if contacto.baja_whatsapp:
        return "baja"
    if not contacto.acepta_whatsapp:
        return "consentimiento"
    return None


def enlace_al_consentimiento(contacto, usuario):
    if contacto is None or not any(usuario.tiene_permiso(p) for p in CAPTURA):
        return ""
    if contacto.titular_id:
        return reverse(
            "titulares:contacto_editar", args=[contacto.titular_id, contacto.pk]
        )
    return reverse(
        "titulares:familia_contacto_editar", args=[contacto.familia_id, contacto.pk]
    )


def enlace_a_la_ficha(contacto, titular, usuario):
    return enlace_al_consentimiento(contacto, usuario) or (
        reverse("titulares:detalle", args=[titular.pk])
        if usuario.tiene_permiso("ver_titulares")
        else ""
    )


def _destinatario(titular, usuario):
    contacto = contactos.principal(titular)
    numero = lector_de_telefonos()(contacto) if contacto else ""
    falta = falta_de(contacto, numero) if contacto else "telefono"
    if falta:
        raise NoSePuedeEnviar(
            FALTAS[falta],
            ficha=enlace_a_la_ficha(contacto, titular, usuario),
            pedir_permiso=falta == "consentimiento",
        )
    return contacto, numero


def _puede_ver(recibo, usuario):
    return ve_ingresos(usuario) or recibo.pago.registrado_por_id == usuario.pk


def _exigir_permisos(recibo, usuario):
    if not usuario.tiene_permiso("enviar_whatsapp") or (
        recibo is not None and not _puede_ver(recibo, usuario)
    ):
        raise PermissionDenied


def exigir_acceso(envio, usuario):
    _exigir_permisos(envio.recibo, usuario)


def clave_del_recibo(recibo):
    return f"recibo-{recibo.pk}-1"


def _obtener_o_crear(clave, usuario, **datos):
    existente = Envio.objects.filter(clave_envio=clave).first()
    if existente is not None:
        return existente
    try:
        with transaction.atomic():
            return Envio.objects.create(
                clave_envio=clave, estado=Envio.PREPARADO, enviado_por=usuario, **datos
            )
    except IntegrityError:
        return Envio.objects.get(clave_envio=clave)


def _plantilla_del_recibo():
    plantilla = PlantillaMensaje.objects.filter(clave=CLAVE_DEL_RECIBO).first()
    if plantilla is None:
        raise NoSePuedeEnviar(SIN_PLANTILLA)
    return plantilla


def preparar_recibo(recibo, usuario):
    _exigir_permisos(recibo, usuario)
    if hasattr(recibo.pago, "reversion"):
        raise NoSePuedeEnviar(CON_REVERSION)
    plantilla = _plantilla_del_recibo()
    contacto, numero = _destinatario(recibo.pago.titular, usuario)
    envio = _obtener_o_crear(
        clave_del_recibo(recibo),
        usuario,
        plantilla=plantilla,
        contacto=contacto,
        titular=recibo.pago.titular,
        recibo=recibo,
        destino_final=numero[-4:],
    )
    return envio, numero


def _cargo_del_aviso(pk):
    return (
        con_efectivo(libro.con_saldo(Cargo.objects.filter(pk=pk)))
        .select_related("concepto", "titular")
        .first()
    )


def preparar_aviso(aviso, cargo_pk, usuario):
    _exigir_permisos(None, usuario)
    cargo = _cargo_del_aviso(cargo_pk)
    if cargo is None or cargo.saldo <= 0:
        raise NoSePuedeEnviar(SIN_ENVIO_DEL_AVISO)
    contacto, numero = _destinatario(cargo.titular, usuario)
    envio = _obtener_o_crear(
        f"aviso-{aviso.pk}-{cargo.pk}",
        usuario,
        plantilla=aviso.plantilla,
        contacto=contacto,
        titular=cargo.titular,
        aviso=aviso,
        cargo=cargo,
        destino_final=numero[-4:],
    )
    return envio, numero


def numero_de(envio):
    return lector_de_telefonos()(envio.contacto)


def texto_del_envio(envio):
    if envio.recibo_id:
        return texto.del_recibo(envio.recibo, envio.contacto, envio.plantilla)
    return texto.del_cargo(
        _cargo_del_aviso(envio.cargo_id), envio.contacto, envio.plantilla
    )


def lleva_imagen(envio):
    return bool(envio.recibo_id and envio.plantilla.clave == CLAVE_DEL_RECIBO) or bool(
        envio.plantilla.imagen_tipo
    )


def imagen_del_envio(envio):
    if envio.recibo_id and envio.plantilla.clave == CLAVE_DEL_RECIBO:
        return recibo_imagen.generar(envio.recibo, Negocio.actual()), PlantillaMensaje.PNG
    guardada = (
        PlantillaMensaje.objects.filter(pk=envio.plantilla_id)
        .values_list("imagen", "imagen_tipo")
        .first()
    )
    if guardada is None or not guardada[1]:
        return None
    return bytes(guardada[0]), guardada[1]


def con_su_contexto():
    return Envio.objects.select_related(
        "plantilla", "contacto", "recibo__pago__titular"
    ).defer("plantilla__imagen")


def _enlace(numero, mensaje):
    try:
        return enlace.crear(numero, mensaje, parametro("whatsapp_modo"))
    except ValueError:
        return ""


def volver_a(recibo_pk):
    if recibo_pk:
        return reverse("cobros:recibo", args=[recibo_pk])
    return reverse("mensajes:recordatorios")


def ventana(envio, numero):
    mensaje = texto_del_envio(envio)
    es_recibo = bool(envio.recibo_id)
    return {
        "envio": envio,
        "contacto": envio.contacto,
        "objeto": f"Recibo {envio.recibo}" if es_recibo else envio.plantilla.nombre,
        "cosa": "Recibo" if es_recibo else "Imagen",
        "volver": volver_a(envio.recibo_id),
        "con_imagen": lleva_imagen(envio),
        "enlace": _enlace(numero, mensaje),
        "hora": timezone.localtime(envio.confirmado_en, zona_negocio()) if envio.confirmado_en else None,
    }


def confirmar(envio, usuario):
    cambiado = Envio.objects.filter(
        pk=envio.pk, estado__in=(Envio.PREPARADO, Envio.SIN_ENVIAR)
    ).update(
        estado=Envio.ENVIADO, confirmado_en=timezone.now(), enviado_por=usuario
    )
    envio.refresh_from_db()
    if cambiado:
        _anotar("mensaje_enviado", envio, usuario)


def deshacer(envio, usuario):
    cambiado = Envio.objects.filter(pk=envio.pk, estado=Envio.ENVIADO).update(
        estado=Envio.SIN_ENVIAR, confirmado_en=None
    )
    envio.refresh_from_db()
    if cambiado:
        _anotar("mensaje_deshecho", envio, usuario)


def _anotar(accion, envio, usuario):
    registrar(
        accion,
        usuario=usuario,
        objeto=envio,
        titular=envio.titular_id,
        datos={
            "plantilla": envio.plantilla.clave,
            "destino_final": envio.destino_final,
            "recibo": str(envio.recibo) if envio.recibo_id else "",
        },
    )


def situacion_del_recibo(recibo, usuario):
    if (
        not usuario.tiene_permiso("enviar_whatsapp")
        or recibo.pago.titular.interno
        or hasattr(recibo.pago, "reversion")
    ):
        return None
    ultimo = Envio.objects.filter(clave_envio=clave_del_recibo(recibo)).first()
    try:
        contacto, numero = _destinatario(recibo.pago.titular, usuario)
    except NoSePuedeEnviar as falta:
        return {"falta": falta, "ultimo": ultimo}
    return {"contacto": contacto, "final": numero[-4:], "ultimo": ultimo}


def _validar_plantilla(plantilla, mensaje, con_imagen):
    if len(mensaje) > variables.LARGO_MAXIMO_TEXTO or not (mensaje or con_imagen):
        raise ValueError(
            f"El mensaje debe tener de 1 a {variables.LARGO_MAXIMO_TEXTO} letras, o llevar una imagen."
        )
    variables.validar(mensaje)


def guardar_plantilla(plantilla, mensaje, subida, quitar):
    es_recibo = plantilla.clave == CLAVE_DEL_RECIBO
    if es_recibo and subida:
        raise ValueError("La imagen del recibo es siempre el recibo.")
    nueva = imagenes.preparar(imagenes.leer_subida(subida)) if subida else None
    con_imagen = es_recibo or bool(nueva) or (bool(plantilla.imagen_tipo) and not quitar)
    _validar_plantilla(plantilla, mensaje, con_imagen)
    plantilla.texto = mensaje
    if nueva:
        plantilla.imagen_tipo, plantilla.imagen = nueva
    elif quitar:
        plantilla.imagen_tipo, plantilla.imagen = "", None
    plantilla.save()


def guardar_configuracion(modo, cambios, usuario):
    if modo not in enlace.BASES:
        raise ValueError("Elige dónde se abre WhatsApp.")
    with transaction.atomic():
        for plantilla, mensaje, subida, quitar in cambios:
            try:
                guardar_plantilla(plantilla, mensaje.strip(), subida, quitar)
            except ValueError as error:
                raise ValueError(f"{plantilla.nombre}: {error}") from error
        Parametro.objects.update_or_create(
            clave="whatsapp_modo", defaults={"valor": modo}
        )
    registrar(
        "mensajes_configurados",
        usuario=usuario,
        datos={"modo": modo, "mensajes": [c[0].clave for c in cambios]},
    )


def _miniaturas():
    guardadas = PlantillaMensaje.objects.exclude(imagen_tipo="").values_list(
        "clave", "imagen", "imagen_tipo"
    )
    return {
        clave: f"data:image/{tipo};base64,{base64.b64encode(bytes(imagen)).decode()}"
        for clave, imagen, tipo in guardadas
    }


def filas_del_panel(formulario, plantillas):
    miniaturas = _miniaturas()
    return [
        {
            "plantilla": p,
            "texto": formulario[f"texto_{p.clave}"],
            "subir": formulario[f"imagen_{p.clave}"],
            "miniatura": miniaturas.get(p.clave),
            "es_recibo": p.clave == CLAVE_DEL_RECIBO,
        }
        for p in plantillas
    ]
