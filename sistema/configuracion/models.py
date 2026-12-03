import re
from zoneinfo import ZoneInfo

from django.db import models
from django.db.models import Q
from django.utils import timezone

VOCABULARIO_BASE = {
    "titular": "Titular",
    "titulares": "Titulares",
    "matricula": "Matrícula",
    "agrupacion": "Agrupación",
    "agrupaciones": "Agrupaciones",
    "familia": "Familia",
    "familias": "Familias",
    "padron": "Padrón",
    "descuento": "Descuento",
    "publico": "Público en general",
}

PLURALES_DERIVADOS = {"matriculas": "matricula", "descuentos": "descuento"}

PARAMETROS = {
    "intentos_antes_de_bloqueo": (5, "Intentos fallidos de inicio de sesión antes de bloquear la cuenta"),
    "minutos_bloqueo_inicial": (1, "Minutos del primer bloqueo; se duplica con cada intento fallido adicional"),
    "minutos_bloqueo_maximo": (1440, "Minutos máximos de bloqueo"),
    "minutos_validez_reingreso": (5, "Minutos que vale el reingreso de contraseña para acciones delicadas"),
    "ventana_codigo_pasos": (1, "Periodos de 30 segundos de tolerancia para los códigos del autenticador"),
    "autenticador_recordar_dias": (30, "Días que un equipo aprobado recuerda el código del autenticador (0, 7, 30 o 90; 0 para pedirlo siempre)"),
    "dias_maximos_delegacion": (30, "Días máximos de una delegación temporal"),
    "intentos_por_equipo_cada_5_minutos": (30, "Intentos de inicio de sesión permitidos por equipo cada 5 minutos"),
    "intentos_codigo_por_solicitud": (5, "Códigos erróneos permitidos por solicitud antes de exigir la bandeja"),
    "intentos_codigo_por_hora": (5, "Códigos por teléfono erróneos por hora, por capturista y por autorizador, antes de bloquear esa vía"),
    "maximo_equipos_pendientes": (50, "Equipos pendientes de aprobación como máximo; los de más de 24 horas se depuran solos"),
    "dia_generacion_cargos": (1, "Día del mes en que se generan los cargos recurrentes"),
    "recargos_tras_alta": ("siguiente_periodo", "Cuándo empiezan los recargos de quien se acaba de dar de alta: siguiente_periodo (lo que vence en el periodo del alta no genera recargo) o desde_alta"),
    "orden_reparto": ("recargos,vencimiento,prioridad", "Orden en que un pago cubre los cargos (recargos, vencimiento, prioridad, separados por comas)"),
    "tope_pago_individual": (5000000, "Importe máximo en centavos de un pago individual sin autorización"),
    "umbral_diferencia_arqueo": (1000, "Diferencia en centavos a partir de la cual el arqueo pide nota y avisa a {rol:recibir_efectivo}"),
    "dias_maximos_efectivo_sin_trasladar": (2, "Días que el efectivo puede quedarse con una persona sin entregarse ni depositarse"),
    "dias_maximos_deposito_sin_conciliar": (5, "Días que un depósito registrado puede quedar sin aparecer en el banco antes de alertar"),
    "confirmaciones_pagador_confiable": (2, "Confirmaciones de un pagador para considerarlo confiable"),
    "aplicar_solo_por_pagador": (0, "1 para aplicar sin revisión los abonos de un pagador confiable aunque no traigan {matricula_min}; 0 para solo sugerirlos"),
    "dias_tolerancia_deposito": (3, "Días de diferencia aceptados entre un depósito de caja y su abono en el banco"),
    "dias_tolerancia_transferencia": (3, "Días de diferencia (0 a 7) en que dos registros de la misma cuenta, importe y sentido se revisan como posible misma transferencia"),
    "serie_recibos_banco": ("B", "Serie de los recibos de pagos por banco"),
    "serie_recibos_saldo_inicial": ("S", "Serie de los recibos de saldo inicial a favor"),
    "dias_alerta_recibos_cancelados": (7, "Días que un recibo cancelado aparece en las alertas"),
    "segundos_ciclo_trabajador": (300, "Segundos entre ciclos del trabajador"),
    "horas_validez_codigo_activacion": (72, "Horas que vale un código de activación de cuenta"),
    "maximo_altas_pendientes_por_capturista": (30, "Altas pendientes que una persona puede tener al mismo tiempo"),
    "prefijo_pais_telefono": (52, "Prefijo de país que se antepone a los teléfonos"),
    "digitos_telefono_nacional": (10, "Dígitos de un teléfono nacional sin prefijo de país"),
    "calendario_corte": ('{"0":"18:00","1":"18:00","2":"18:00","3":"18:00","4":"18:00","5":"18:00"}', "Días con corte de caja y hora límite de cada uno"),
    "dia_corte_mayor": (1, "Día del mes en que se genera el corte mayor del mes anterior (1 a 28)"),
    "dias_plazo_corte_mayor": (5, "Días para cerrar el corte mayor antes de que se cierre solo marcado sin revisar"),
    "dia_semana_cobranza": (1, "Día de la semana de la lista de cobranza automática (1 lunes a 7 domingo; 0 para no generarla)"),
    "hora_respaldo": ("02:00", "Hora del respaldo diario (HH:MM, hora del negocio)"),
    "control_denominaciones": (1, "1 para contar billetes y monedas en cada movimiento de efectivo; 0 para escribir solo importes"),
    "aviso_control_denominaciones": (0, "1 mientras falte avisar que la actualización encendió el conteo de billetes y monedas"),
    "periodo_retiros": ("dia", "Periodo en que se cuentan los topes de retiros (dia o semana)"),
    "tope_retiro_individual": (0, "Importe máximo en centavos de un retiro de caja sin autorización"),
    "tope_retiros_periodo": (0, "Importe máximo en centavos de los retiros de una caja en el periodo sin autorización"),
    "maximo_retiros_periodo": (0, "Número máximo de retiros de una caja en el periodo sin autorización"),
    "maximo_efectivo_caja": (0, "Efectivo máximo en centavos en una caja antes de avisar que se entregue (0 sin aviso)"),
    "dias_retiro_sin_revisar": (3, "Días que un retiro puede quedar sin revisar antes de avisar a {rol:revisar_retiros}"),
    "serie_retiros": ("R", "Serie de los folios de retiros de caja"),
    "intentos_verificar_recibo_por_hora": (20, "Verificaciones de recibo fallidas por hora, por persona y por equipo, antes de bloquear la verificación"),
    "propuestas_cambio_sin_cobro": (10, "Propuestas de cambio sin cobro registrado que se permiten por turno"),
    "tope_aplicado_sin_respaldo": (0, "Importe máximo en centavos de pagos aplicados desde archivos editables de la carpeta vigilada sin respaldo de un estado en PDF (0 retiene todo archivo editable)"),
    "tope_pago_carpeta": (0, "Importe máximo en centavos de un pago aplicado solo desde un archivo editable de la carpeta vigilada (0 sin tope individual)"),
    "dias_sin_respaldo_alerta": (45, "Días que un pago aplicado desde un archivo editable puede quedar sin un estado en PDF que lo respalde antes de alertar"),
    "modulo_inventario": (0, "1 para usar el inventario; 0 para ocultarlo"),
    "devoluciones_inventario": (0, "1 para aceptar devoluciones de artículos vendidos; 0 para no aceptarlas"),
    "dias_devolucion": (15, "Días después de la venta en que se acepta una devolución de artículos"),
    "dias_conteo_sin_aprobar": (2, "Días que un conteo de inventario puede esperar aprobación antes de avisar a {rol:aprobar_solicitudes}"),
    "serie_devoluciones": ("D", "Serie de los recibos de saldo a favor por devolución de artículos"),
    "tramos_cartera": ("30,60,90", "Días en que se parten los tramos de antigüedad de la cartera vencida, de menor a mayor y separados por comas"),
    "tamano_hoja": ("carta", "Tamaño de hoja de los PDF (carta o a4)"),
    "pedir_consentimiento": (1, "1 para pedir la constancia de consentimiento de datos al dar de alta; 0 para no pedirla"),
    "texto_consentimiento": ("Se entregó el aviso de privacidad y se obtuvo el consentimiento", "Texto de la constancia de consentimiento de datos al dar de alta"),
    "apellidos_obligatorios": (1, "1 para exigir apellidos al dar de alta; 0 para permitir altas sin apellidos (por ejemplo, empresas)"),
    "respaldos_diarios": (30, "Respaldos diarios que se conservan (nunca menos de 7)"),
    "respaldos_mensuales": (12, "Respaldos mensuales que se conservan"),
    "horas_alerta_respaldo": (48, "Horas sin un respaldo correcto antes de avisar (a lo más 168)"),
    "dias_prueba_restauracion": (30, "Días entre pruebas de restauración (a lo más 180)"),
    "rechazos_antes_de_autorizar": (3, "Retiros rechazados por tope en un turno antes de que el siguiente pida autorización"),
    "porcentaje_aviso_tope": (80, "Porcentaje del tope de retiros del periodo en el que se avisa que se está por alcanzar"),
    "avisos_maximo_semana": (2, "Avisos de WhatsApp que una persona puede recibir en 7 días (1 a 14)"),
    "avisos_dias_sin_envio": ("6", "Días de la semana sin recordatorios de WhatsApp (0 lunes a 6 domingo, separados por comas; vacío para ninguno)"),
    "whatsapp_modo": ("app", "Dónde se abre WhatsApp al mandar un mensaje: app (aplicación de esta computadora) o web (WhatsApp Web en el navegador)"),
    "transferencias_recepcion": (1, "1 para registrar transferencias con la clave de rastreo que teclea recepción; 0 para apagarlo"),
    "transferencias_reintentos": ("5,30,120", "Minutos desde el aviso en que se vuelve a revisar una transferencia que todavía no se refleja (de 1 a 3 valores crecientes, cada uno de 1 a 1440, separados por comas)"),
    "se_da_credito": (1, "1 si los clientes pueden quedar a deber (ventas y cargos a cuenta); 0 si todo se paga en el momento"),
    "facturas_activas": (1, "1 para preparar facturas; 0 para ocultarlas por completo"),
    "facturas_colegiaturas": (0, "1 para pedir CURP, nivel y clave RVOE del {titular_min} al preparar facturas de colegiaturas; 0 para no pedirlos"),
    "facturas_programa": ("", "Enlace https:// del programa con el que el negocio hace sus facturas (vacía si no se usa)"),
    "porcentaje_existencia_baja": (20, "Porcentaje de su nivel de referencia (existencia tras su última entrada o conteo aprobado) en o bajo el cual un artículo tiene existencia baja"),
}

ESPECIALES = (
    "autenticador_recordar_dias",
    "calendario_corte",
    "recargos_tras_alta",
    "control_denominaciones",
    "aviso_control_denominaciones",
    "periodo_retiros",
    "tope_retiro_individual",
    "tope_retiros_periodo",
    "maximo_retiros_periodo",
    "maximo_efectivo_caja",
    "dias_retiro_sin_revisar",
    "tope_aplicado_sin_respaldo",
    "tope_pago_carpeta",
    "modulo_inventario",
    "devoluciones_inventario",
    "dias_devolucion",
    "dias_conteo_sin_aprobar",
    "porcentaje_existencia_baja",
    "prefijo_pais_telefono",
    "digitos_telefono_nacional",
    "tamano_hoja",
    "apellidos_obligatorios",
    "pedir_consentimiento",
    "texto_consentimiento",
    "avisos_maximo_semana",
    "avisos_dias_sin_envio",
    "whatsapp_modo",
    "transferencias_recepcion",
    "transferencias_reintentos",
    "se_da_credito",
    "facturas_activas",
    "facturas_colegiaturas",
    "facturas_programa",
)


class Negocio(models.Model):
    nombre = models.CharField(max_length=150)
    nota_ficha = models.TextField(blank=True)
    zona_horaria = models.CharField(max_length=64, default="America/Mexico_City")
    moneda = models.CharField(max_length=3, default="MXN")
    sede = models.PositiveSmallIntegerField(default=0)
    ranuras = models.PositiveSmallIntegerField(default=10)
    longitud_matricula = models.PositiveSmallIntegerField(default=7)
    contador_matricula = models.BigIntegerField(default=0)
    cobro_desde = models.DateField(null=True, blank=True)
    periodo_cerrado_hasta = models.DateField(null=True, blank=True)
    carpeta_respaldo = models.CharField(max_length=400, blank=True)
    carpeta_banco = models.CharField(max_length=400, blank=True)
    clave_recuperacion_pendiente = models.BooleanField(default=True)
    plantilla = models.CharField(max_length=40, blank=True)
    configurado = models.BooleanField(default=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="negocio_unico"),
            models.CheckConstraint(condition=Q(longitud_matricula__gte=5, longitud_matricula__lte=12), name="negocio_longitud"),
            models.CheckConstraint(condition=Q(ranuras__gte=1), name="negocio_ranuras"),
            models.CheckConstraint(condition=Q(sede__lt=models.F("ranuras")), name="negocio_sede"),
            models.CheckConstraint(condition=Q(contador_matricula__gte=0), name="negocio_contador"),
        ]

    def __str__(self):
        return self.nombre

    @classmethod
    def actual(cls):
        return cls.objects.filter(pk=1).first()

    @property
    def matriculas_emitidas(self):
        return self.contador_matricula > 0


class Vocabulario(models.Model):
    clave = models.CharField(max_length=30, unique=True, choices=[(k, k) for k in VOCABULARIO_BASE])
    texto = models.CharField(max_length=60)

    def __str__(self):
        return f"{self.clave}: {self.texto}"


class Parametro(models.Model):
    clave = models.CharField(max_length=60, unique=True, choices=[(k, k) for k in PARAMETROS])
    valor = models.CharField(max_length=300)

    def __str__(self):
        return f"{self.clave}={self.valor}"


SIN_TILDE = str.maketrans("áéíóú", "aeiou")


def minuscula(texto):
    if len(texto) > 1 and texto[1].isupper():
        return texto
    return texto[:1].lower() + texto[1:]


def plural(texto):
    primera, espacio, resto = texto.partition(" ")
    if not primera or not primera[-1].isalpha():
        return texto
    final = primera[-1].lower()
    if len(primera) > 1 and primera.isupper():
        nueva = primera
    elif final in "aeiouáéó":
        nueva = primera + "s"
    elif final in "sx":
        nueva = primera
    elif final == "z":
        nueva = primera[:-1] + ("C" if primera[-1].isupper() else "c") + "es"
    else:
        nueva = primera
        if len(primera) > 2 and primera[-2] in "áéíóú" and final in "ns":
            nueva = primera[:-2] + primera[-2].translate(SIN_TILDE) + primera[-1]
        nueva += "es"
    return nueva + espacio + resto


class Textos(dict):
    def __missing__(self, clave):
        if clave.endswith("_min"):
            return minuscula(self[clave[:-4]])
        if clave in PLURALES_DERIVADOS:
            return plural(self[PLURALES_DERIVADOS[clave]])
        raise KeyError(clave)

    def get(self, clave, defecto=None):
        try:
            return self[clave]
        except KeyError:
            return defecto

    def __contains__(self, clave):
        return dict.__contains__(self, clave)


def vocabulario():
    textos = Textos(VOCABULARIO_BASE)
    textos.update(dict(Vocabulario.objects.filter(clave__in=VOCABULARIO_BASE).values_list("clave", "texto")))
    return textos


MARCADOR_VOCABULARIO = re.compile(r"\{([a-z_]+)\}")


def con_vocabulario(texto, voc=None):
    voc = voc if voc is not None else vocabulario()

    def cambio(encontrado):
        valor = voc.get(encontrado.group(1))
        return encontrado.group(0) if valor is None else str(valor)

    return MARCADOR_VOCABULARIO.sub(cambio, str(texto))


def opciones_vocabulario(opciones, voc=None):
    voc = voc if voc is not None else vocabulario()
    return [(clave, con_vocabulario(texto, voc)) for clave, texto in opciones]


ROL_EN_TEXTO = re.compile(r"\{rol:([a-z_]+)\}")


def con_roles(texto):
    from cuentas.permisos import quienes

    return ROL_EN_TEXTO.sub(lambda encontrado: quienes(encontrado.group(1)), texto)


def descripcion_parametro(clave):
    return con_roles(con_vocabulario(PARAMETROS[clave][1]))


def parametro(clave):
    base = PARAMETROS[clave][0]
    valor = Parametro.objects.filter(clave=clave).values_list("valor", flat=True).first()
    if valor is None:
        return base
    if isinstance(base, str):
        return valor
    try:
        return int(valor)
    except ValueError:
        return base


def inventario_activo():
    return bool(parametro("modulo_inventario"))


def zona_negocio():
    negocio = Negocio.actual()
    return ZoneInfo(negocio.zona_horaria) if negocio else timezone.get_default_timezone()


def hoy_negocio():
    return timezone.localtime(timezone.now(), zona_negocio()).date()


class Tarea(models.Model):
    nombre = models.CharField(max_length=60, unique=True)
    ultima_ejecucion = models.DateTimeField(null=True, blank=True)
    ultima_fecha = models.DateField(null=True, blank=True)
    exito = models.BooleanField(default=True)
    resultado = models.CharField(max_length=500, blank=True)
    ejecuciones = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


PATRON_COLOR = r"^#[0-9A-Fa-f]{6}\Z"


class MarcaNegocio(models.Model):
    color_principal = models.CharField(max_length=7, blank=True)
    color_acento = models.CharField(max_length=7, blank=True)
    color_barra = models.CharField(max_length=7, blank=True)
    logo = models.CharField(max_length=40, blank=True)
    logo_tipo = models.CharField(max_length=4, blank=True)
    logo_sha256 = models.CharField(max_length=64, blank=True)
    version = models.PositiveIntegerField(default=0)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="marca_unica"),
            models.CheckConstraint(condition=Q(color_principal="") | Q(color_principal__regex=PATRON_COLOR), name="marca_color_principal"),
            models.CheckConstraint(condition=Q(color_acento="") | Q(color_acento__regex=PATRON_COLOR), name="marca_color_acento"),
            models.CheckConstraint(condition=Q(color_barra="") | Q(color_barra__regex=PATRON_COLOR), name="marca_color_barra"),
            models.CheckConstraint(condition=(Q(color_principal="") & Q(color_acento="")) | (~Q(color_principal="") & ~Q(color_acento="")), name="marca_colores_juntos"),
            models.CheckConstraint(condition=Q(logo="") | Q(logo__regex=r"^[0-9a-f]{32}\.(jpg|png)\Z"), name="marca_logo_nombre"),
        ]

    def __str__(self):
        return "Marca del negocio"

    @property
    def con_colores(self):
        return bool(self.color_principal and self.color_acento)


class AvanceAsistente(models.Model):
    dispositivo = models.ForeignKey("cuentas.Dispositivo", null=True, blank=True, on_delete=models.SET_NULL, related_name="avance")
    paso = models.CharField(max_length=20)
    estado = models.JSONField(default=dict)
    secreto_cifrado = models.TextField(blank=True)
    plantilla_aplicada = models.BooleanField(default=False)
    huella_plantilla = models.CharField(max_length=64, blank=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="avance_asistente_unico")]

    def __str__(self):
        return "Avance del asistente"
