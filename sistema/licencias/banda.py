from django.urls import reverse

PERMISO = "administrar_licencia"


def _dias(cantidad):
    return f"{cantidad} día" if cantidad == 1 else f"{cantidad} días"


def _texto(situacion):
    if situacion.estado == "por_activar":
        return f"Activa tu licencia. {'Queda' if situacion.faltan == 1 else 'Quedan'} {_dias(situacion.faltan)}."
    if situacion.estado == "gracia":
        return f"La licencia ya venció. Ponla al corriente: {'queda' if situacion.faltan == 1 else 'quedan'} {_dias(situacion.faltan)} de plazo."
    return "La licencia venció. El programa solo permite consultar, descargar y respaldar."


def para(situacion, permisos):
    if situacion.estado not in ("por_activar", "gracia", "solo_consulta"):
        return None
    puede = PERMISO in permisos
    if situacion.estado == "por_activar" and not puede:
        return None
    return {
        "texto": _texto(situacion),
        "clase": "error" if situacion.estado == "solo_consulta" else "warning",
        "enlace": reverse("licencias:estado") if puede else "",
    }
