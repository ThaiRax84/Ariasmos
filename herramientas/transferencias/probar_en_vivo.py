import argparse
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sistema"))

from transferencias import cep, comprobante, instituciones


def leer_fecha(texto):
    fecha = comprobante.fecha_de(texto)
    if fecha is None:
        raise argparse.ArgumentTypeError(f"fecha no reconocida: {texto}")
    return fecha


def leer_monto(texto):
    monto = comprobante.monto_de(texto)
    if monto is None:
        raise argparse.ArgumentTypeError(f"monto no reconocido: {texto}")
    return monto


def institucion(texto):
    texto = str(texto or "").strip()
    encontrada = instituciones.por_clave(texto) or (instituciones.de_clabe(texto) if re.fullmatch(r"\d{3}|\d{18}", texto) else None) or instituciones.de_texto(texto, etiquetado=True)
    if encontrada is None:
        raise SystemExit(f"No reconozco la institución «{texto}». Usa su nombre, su clave de 5 dígitos o los 3 primeros dígitos de su CLABE.")
    return encontrada


def grabador(carpeta):
    carpeta.mkdir(parents=True, exist_ok=True)
    contador = [0]

    def fabrica(ajustes):
        pedir = cep.transporte_urllib(ajustes)

        def grabar(metodo, ruta, datos=None):
            estado, cuerpo = pedir(metodo, ruta, datos)
            contador[0] += 1
            nombre = re.sub(r"[^A-Za-z0-9]+", "_", f"{contador[0]:02d}-{metodo}-{ruta or 'inicio'}-{estado}")
            (carpeta / f"{nombre}.bin").write_bytes(cuerpo)
            return estado, cuerpo

        return grabar

    return fabrica


def argumentos(argv=None):
    p = argparse.ArgumentParser(description="Prueba en vivo de la consulta del CEP con una transferencia real. Haz pocas consultas: Banxico limita el número por minuto.")
    p.add_argument("--comprobante", type=Path, help="PDF o texto del comprobante de la transferencia")
    p.add_argument("--fecha", type=leer_fecha, help="día de la transferencia, por ejemplo 2026-12-01 o 01/12/2026")
    p.add_argument("--rastreo", help="clave de rastreo")
    p.add_argument("--referencia", help="referencia numérica (si no hay clave de rastreo)")
    p.add_argument("--emisor", help="banco o app desde donde se envió (nombre, clave de 5 dígitos o CLABE del que pagó)")
    p.add_argument("--cuenta", required=True, help="CLABE del negocio que recibió la transferencia")
    p.add_argument("--monto", type=leer_monto, help="monto, por ejemplo 3500.00")
    p.add_argument("--solo-estado", action="store_true", help="solo el estado del pago, sin bajar el CEP")
    p.add_argument("--catalogo", action="store_true", help="compara la lista de instituciones de Banxico del día con datos/instituciones.json")
    p.add_argument("--guardar", type=Path, help="carpeta donde guardar las respuestas tal cual (contienen datos personales: no las compartas)")
    p.add_argument("--agente", default=cep.AJUSTES.agente, help="User-Agent que se manda a Banxico")
    p.add_argument("--base", default=cep.AJUSTES.base_url, help=argparse.SUPPRESS)
    return p.parse_args(argv)


def desde_comprobante(opciones):
    lectura = comprobante.leer(opciones.comprobante.read_bytes())
    print("Lectura del comprobante:")
    for campo in ("legible", "motivo", "clave_rastreo", "fecha", "monto", "banco_emisor", "banco_emisor_nombre", "banco_emisor_por", "referencia", "concepto", "cuenta_destino", "faltan"):
        print(f"  {campo}: {getattr(lectura, campo)}")
    respuestas = {"clave_rastreo": opciones.rastreo, "referencia": opciones.referencia, "banco_emisor": institucion(opciones.emisor).nombre if opciones.emisor else None}
    respuestas.update({"fecha": opciones.fecha.isoformat() if opciones.fecha else None, "monto": f"{opciones.monto / 100:.2f}" if opciones.monto else None})
    lectura = comprobante.completar(lectura, {k: v for k, v in respuestas.items() if v})
    preparacion = comprobante.preparar(lectura, [opciones.cuenta])
    print(f"  alertas: {preparacion.alertas}")
    if preparacion.consulta is None:
        raise SystemExit("Faltan datos: " + " ".join(preparacion.preguntas))
    return preparacion.consulta


def desde_argumentos(opciones):
    if not (opciones.fecha and opciones.monto and opciones.emisor and (opciones.rastreo or opciones.referencia)):
        raise SystemExit("Sin comprobante hacen falta --fecha, --monto, --emisor y --rastreo o --referencia.")
    criterio, valor = (cep.RASTREO, opciones.rastreo) if opciones.rastreo else (cep.REFERENCIA, opciones.referencia)
    receptor = institucion(opciones.cuenta)
    return {
        "fecha": opciones.fecha, "criterio": criterio, "valor": valor, "emisor": institucion(opciones.emisor).clave,
        "receptor": receptor.clave, "cuenta": opciones.cuenta, "monto_centavos": opciones.monto,
    }


def comparar_catalogo(fecha, ajustes, transporte):
    del_dia = dict(cep.instituciones_del_dia(fecha, ajustes=ajustes, transporte=transporte))
    locales = {i.clave: i.nombre for i in instituciones.catalogo().lista}
    print(f"Banxico lista {len(del_dia)} instituciones para {fecha:%d/%m/%Y}; el archivo local tiene {len(locales)}.")
    for clave in sorted(set(del_dia) - set(locales)):
        print(f"  falta en el archivo local: {clave} {del_dia[clave]}")
    for clave in sorted(set(locales) - set(del_dia)):
        print(f"  ya no está en Banxico (o cambió de clave): {clave} {locales[clave]}")


def mostrar(resultado):
    print("Resultado:")
    for campo, valor in resultado.datos().items():
        if valor not in (None, "", {}):
            print(f"  {campo}: {valor}")


def main(argv=None):
    opciones = argumentos(argv)
    ajustes = cep.Ajustes(agente=opciones.agente, base_url=opciones.base)
    transporte = grabador(opciones.guardar) if opciones.guardar else None
    if opciones.catalogo:
        comparar_catalogo(opciones.fecha or date.today(), ajustes, transporte)
        return
    consulta = desde_comprobante(opciones) if opciones.comprobante else desde_argumentos(opciones)
    print(f"Consulta: {consulta}")
    mostrar(cep.consultar(**consulta, solo_estado=opciones.solo_estado, ajustes=ajustes, transporte=transporte))


if __name__ == "__main__":
    main()
