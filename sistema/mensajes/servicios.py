import base64

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from auditoria.servicios import registrar
from cobros import libro, recibo_imagen
from cobros.models import Cargo, Recibo
from configuracion.models import Negocio, Parametro, parametro, zona_negocio
from cuentas.permisos import ve_ingresos, ve_ingresos_o_propio
from nucleo import telefono
from rezagos.calculo import con_efectivo
from titulares import contactos
from titulares.models import Titular
from titulares.views import CAPTURA

from . import enlace, imagenes, texto, variables
from .models import Envio, PlantillaMensaje

CLAVE_DEL_RECIBO = "recibo"
CON_REVERSION = "Ese pago fue cancelado: no se manda su recibo por WhatsApp."
SIN_PLANTILLA = "Falta el mensaje del recibo. Un administrador puede escribirlo en «Mensajes por WhatsApp»."
SIN_ENVIO_DEL_AVISO = "Ese recordatorio ya no toca hoy."
PAGO_CANCELADO = "El pago se canceló"
SIN_TELEFONO_DEL_NEGOCIO = "Falta el teléfono del negocio para mandarte una prueba."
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


def destinatario(titular, usuario):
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


def tiene_acceso(usuario, recibo=None):
    return (
        usuario.tiene_permiso("enviar_whatsapp")
        and usuario.tiene_permiso("ver_titulares")
        and (recibo is None or ve_ingresos_o_propio(usuario, recibo.pago.registrado_por_id))
    )


def exigir_permisos(usuario, recibo=None):
    if not tiene_acceso(usuario, recibo):
        raise PermissionDenied


def exigir_acceso(envio, usuario):
    exigir_permisos(usuario, envio.recibo)


def clave_del_recibo(recibo):
    return f"recibo-{recibo.pk}-1"


def obtener_o_crear(clave, usuario, **datos):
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


def comprobar_enlace(contacto, numero, mensaje):
    try:
        return enlace.crear(numero, mensaje, parametro("whatsapp_modo"))
    except enlace.TelefonoNoValido as error:
        raise NoSePuedeEnviar(f"Revisa el teléfono de {contacto.nombre}.") from error
    except ValueError as error:
        raise NoSePuedeEnviar(str(error)) from error


def preparar_recibo(recibo, usuario):
    exigir_permisos(usuario, recibo)
    if hasattr(recibo.pago, "reversion"):
        raise NoSePuedeEnviar(CON_REVERSION)
    plantilla = _plantilla_del_recibo()
    contacto, numero = destinatario(recibo.pago.titular, usuario)
    comprobar_enlace(contacto, numero, texto.del_recibo(recibo, contacto, plantilla))
    return obtener_o_crear(
        clave_del_recibo(recibo),
        usuario,
        plantilla=plantilla,
        contacto=contacto,
        titular=recibo.pago.titular,
        recibo=recibo,
        destino_final=numero[-4:],
    )


def _cargo_del_aviso(pk):
    return (
        con_efectivo(libro.con_saldo(Cargo.objects.filter(pk=pk)))
        .select_related("concepto", "titular")
        .first()
    )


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
    if cancelado(envio):
        return None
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


def imagen_del_recibo(recibo):
    if hasattr(recibo.pago, "reversion"):
        return None
    return recibo_imagen.generar(recibo, Negocio.actual())


def con_su_contexto():
    return Envio.objects.select_related(
        "plantilla", "contacto", "recibo__pago__titular", "recibo__pago__reversion"
    ).defer("plantilla__imagen")


def cancelado(envio):
    return bool(envio.recibo_id) and hasattr(envio.recibo.pago, "reversion")


def volver_a(recibo_pk):
    if recibo_pk:
        return reverse("cobros:recibo", args=[recibo_pk])
    return reverse("mensajes:recordatorios")


def _titulos(envio, con_imagen):
    if not con_imagen:
        return "Mensaje listo", ""
    if envio.recibo_id:
        return "Recibo listo", "Recibo copiado"
    return "Imagen lista", "Imagen copiada"


def ventana(envio):
    cancela = cancelado(envio)
    con_imagen = lleva_imagen(envio) and not cancela
    enlace_listo, sin_enlace = "", ""
    if not cancela:
        try:
            enlace_listo = comprobar_enlace(
                envio.contacto, numero_de(envio), texto_del_envio(envio)
            )
        except NoSePuedeEnviar as falta:
            sin_enlace = str(falta)
    listo, copiado = _titulos(envio, con_imagen)
    return {
        "envio": envio,
        "contacto": envio.contacto,
        "objeto": f"Recibo {envio.recibo}" if envio.recibo_id else envio.plantilla.nombre,
        "titulo_listo": listo,
        "titulo_copiado": copiado,
        "volver": volver_a(envio.recibo_id),
        "con_imagen": con_imagen,
        "cancelado": cancela,
        "enlace": enlace_listo,
        "sin_enlace": sin_enlace,
        "hora": timezone.localtime(envio.confirmado_en, zona_negocio()) if envio.confirmado_en else None,
    }


def confirmar(envio, usuario):
    pendiente = Envio.objects.filter(
        pk=envio.pk, estado__in=(Envio.PREPARADO, Envio.SIN_ENVIAR)
    )
    if cancelado(envio):
        pendiente.update(estado=Envio.SIN_ENVIAR, motivo=PAGO_CANCELADO)
        envio.refresh_from_db()
        return
    cambiado = pendiente.update(
        estado=Envio.ENVIADO,
        confirmado_en=timezone.now(),
        enviado_por=usuario,
        motivo="",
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
        not tiene_acceso(usuario, recibo)
        or recibo.pago.titular.interno
        or hasattr(recibo.pago, "reversion")
    ):
        return None
    ultimo = Envio.objects.filter(clave_envio=clave_del_recibo(recibo)).first()
    try:
        contacto, numero = destinatario(recibo.pago.titular, usuario)
        plantilla = _plantilla_del_recibo()
    except NoSePuedeEnviar as falta:
        return {"falta": falta, "ultimo": ultimo}
    return {
        "contacto": contacto,
        "final": numero[-4:],
        "ultimo": ultimo,
        "mensaje": texto.del_recibo(recibo, contacto, plantilla),
    }


def _validar_plantilla(mensaje, con_imagen):
    if len(mensaje) > variables.LARGO_MAXIMO_TEXTO or not (mensaje or con_imagen):
        raise ValueError(
            f"El mensaje debe tener de 1 a {variables.LARGO_MAXIMO_TEXTO} letras, o llevar una imagen."
        )
    if not enlace.cabe_en_una_plantilla(mensaje):
        raise ValueError(enlace.DEMASIADO_LARGO)
    variables.validar(mensaje)


def guardar_plantilla(plantilla, mensaje, subida, quitar):
    es_recibo = plantilla.clave == CLAVE_DEL_RECIBO
    if es_recibo and subida:
        raise ValueError("La imagen del recibo es siempre el recibo.")
    nueva = imagenes.preparar(imagenes.leer_subida(subida)) if subida else None
    con_imagen = es_recibo or bool(nueva) or (bool(plantilla.imagen_tipo) and not quitar)
    _validar_plantilla(mensaje, con_imagen)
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


def contacto_del_negocio():
    propio = Titular.todos.filter(interno=True).first()
    contacto = contactos.principal(propio) if propio else None
    return contacto, lector_de_telefonos()(contacto) if contacto else ""


def _recibo_de_prueba(usuario):
    recibos = Recibo.objects.filter(
        pago__reversion__isnull=True, pago__titular__interno=False
    ).select_related("pago__titular", "pago__reversion")
    if not ve_ingresos(usuario):
        recibos = recibos.filter(pago__registrado_por=usuario)
    return recibos.order_by("-emitido", "-pk").first()


def imagen_de_prueba(usuario):
    recibo = _recibo_de_prueba(usuario)
    return imagen_del_recibo(recibo) if recibo else None


def ventana_de_prueba(usuario):
    contacto, numero = contacto_del_negocio()
    if not numero:
        raise NoSePuedeEnviar(SIN_TELEFONO_DEL_NEGOCIO)
    mensaje = variables.rellenar(_plantilla_del_recibo().texto, variables.EJEMPLOS)
    con_imagen = _recibo_de_prueba(usuario) is not None
    return {
        "enlace": comprobar_enlace(contacto, numero, mensaje),
        "con_imagen": con_imagen,
        "titulo_listo": "Recibo de prueba listo" if con_imagen else "Mensaje de prueba listo",
        "titulo_copiado": "Recibo de prueba copiado" if con_imagen else "",
    }
