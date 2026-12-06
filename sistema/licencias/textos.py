ESTADOS = {
    "libre": "Este programa no usa licencia. Todo funciona con normalidad.",
    "por_activar": "La licencia todavía no está activada, pero el programa funciona con normalidad hasta que termine el plazo para activarla.",
    "vigente": "La licencia está vigente y todo funciona con normalidad.",
    "gracia": "La licencia ya venció, pero todavía estás en el plazo de gracia: todo funciona con normalidad. Pon al corriente el pago antes de que termine.",
}
MOTIVOS = {
    "revocada": "La licencia fue cancelada. El programa solo permite consultar, descargar y respaldar.",
    "vencida": "La licencia venció y el plazo de gracia terminó. El programa solo permite consultar, descargar y respaldar.",
    "llaves": "El archivo con las llaves de la licencia está dañado, por seguridad el programa solo permite consultar, descargar y respaldar. Pide ayuda a quien te dio el programa.",
    "sin_licencia": "No se activó la licencia a tiempo. El programa solo permite consultar, descargar y respaldar.",
}
AVISOS = {
    "pago_pendiente": "El código es correcto, pero el pago de la licencia todavía no está registrado. Cuando se registre, el programa lo detecta solo.",
    "rechazada": "El código no sirve: puede estar mal escrito, haber vencido o haberse usado ya. Revísalo o pide uno nuevo.",
    "sin_conexion": "No hay internet o no se pudo llegar al servidor de licencias. Revisa la conexión y vuelve a intentar.",
    "llaves": "El archivo con las llaves de la licencia está dañado, así que no se puede activar. Pide ayuda a quien te dio el programa.",
    "apagada": "Este programa no usa licencia, así que no hay nada que activar.",
}
RENOVACION = {
    "renovada": "Tu licencia está al día.",
    "sin_conexion": "No se pudo conectar. Revisa tu Internet e inténtalo otra vez.",
    "apagada": "Primero activa tu licencia con tu código.",
}
RENOVACION_FALLIDA = "Tu licencia no se pudo actualizar. Comunícate con quien te dio el programa."
FRENO = "Demasiados intentos desde este equipo. Espera unos minutos."
