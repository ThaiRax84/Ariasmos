REGIMENES = (
    ("601", "General de Ley Personas Morales"),
    ("603", "Personas Morales con Fines no Lucrativos"),
    ("605", "Sueldos y salarios e ingresos asimilados a salarios"),
    ("606", "Arrendamiento"),
    ("607", "Régimen de enajenación o adquisición de bienes"),
    ("608", "Demás ingresos"),
    ("610", "Residentes en el extranjero sin establecimiento permanente en México"),
    ("611", "Ingresos por dividendos (socios y accionistas)"),
    ("612", "Personas físicas con actividades empresariales y profesionales"),
    ("614", "Ingresos por intereses"),
    ("615", "Régimen de los ingresos por obtención de premios"),
    ("616", "Sin obligaciones fiscales"),
    ("620", "Sociedades cooperativas de producción que optan por diferir sus ingresos"),
    ("621", "Incorporación fiscal"),
    ("622", "Actividades agrícolas, ganaderas, silvícolas y pesqueras"),
    ("623", "Opcional para grupos de sociedades"),
    ("624", "Coordinados"),
    ("625", "Actividades empresariales con ingresos a través de plataformas tecnológicas"),
    ("626", "Régimen simplificado de confianza"),
    ("628", "Hidrocarburos"),
    ("629", "Regímenes fiscales preferentes y empresas multinacionales"),
    ("630", "Enajenación de acciones en bolsa de valores"),
)

USOS = (
    ("G01", "Adquisición de mercancías"),
    ("G02", "Devoluciones, descuentos o bonificaciones"),
    ("G03", "Gastos en general"),
    ("I01", "Construcciones"),
    ("I02", "Mobiliario y equipo de oficina por inversiones"),
    ("I03", "Equipo de transporte"),
    ("I04", "Equipo de cómputo y accesorios"),
    ("I05", "Dados, troqueles, moldes, matrices y herramental"),
    ("I06", "Comunicaciones telefónicas"),
    ("I07", "Comunicaciones satelitales"),
    ("I08", "Otra maquinaria y equipo"),
    ("D01", "Honorarios médicos, dentales y gastos hospitalarios"),
    ("D02", "Gastos médicos por incapacidad o discapacidad"),
    ("D03", "Gastos funerales"),
    ("D04", "Donativos"),
    ("D05", "Intereses reales por créditos hipotecarios de casa habitación"),
    ("D06", "Aportaciones voluntarias al SAR"),
    ("D07", "Primas por seguros de gastos médicos"),
    ("D08", "Gastos de transportación escolar obligatoria"),
    ("D09", "Depósitos en cuentas para el ahorro y planes de pensiones"),
    ("D10", "Pagos por servicios educativos (colegiaturas)"),
    ("S01", "Sin efectos fiscales"),
    ("CP01", "Pagos"),
    ("CN01", "Nómina"),
)

_GASTOS = ("G01", "G02", "G03")
_INVERSIONES = tuple(clave for clave, _ in USOS if clave.startswith("I"))
_PERSONALES = tuple(clave for clave, _ in USOS if clave.startswith("D"))
_GENERALES = _GASTOS + _INVERSIONES + ("S01", "CP01")
_PERSONAS_FISICAS = _GENERALES + _PERSONALES

_POR_REGIMEN = {
    **{clave: _PERSONAS_FISICAS for clave in ("606", "607", "608", "611", "612", "614", "615", "621", "625", "626")},
    "605": _PERSONAS_FISICAS + ("CN01",),
    "610": ("S01", "CP01"),
    "616": ("S01",),
}

CLAVES_REGIMEN = frozenset(clave for clave, _ in REGIMENES)
CLAVES_USO = frozenset(clave for clave, _ in USOS)


def usos_de(regimen):
    if regimen not in CLAVES_REGIMEN:
        return ()
    admitidos = _POR_REGIMEN.get(regimen, _GENERALES)
    return tuple(clave for clave, _ in USOS if clave in admitidos)


def regimenes_de(uso):
    return tuple(clave for clave, _ in REGIMENES if uso in usos_de(clave))


def nombre_de_regimen(clave):
    return dict(REGIMENES).get(clave, clave)


def nombre_de_uso(clave):
    return dict(USOS).get(clave, clave)
