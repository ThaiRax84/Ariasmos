import hmac
import json

from nucleo import cifrado_enlace as cifrado

from .motor import CentralMintio


def _llave_de_recuperacion(llaves, privada, negocio):
    def llave_de(epoca, envolturas):
        if epoca not in llaves and cifrado.ID_RECUPERACION in envolturas:
            contexto = cifrado.contexto_envoltura(negocio, epoca, cifrado.ID_RECUPERACION)
            llaves[epoca] = cifrado.desenvolver(envolturas[cifrado.ID_RECUPERACION], privada, contexto)
        return llaves.get(epoca)

    return llave_de


def _verificar_inicio(entrada, negocio, llave_de, llave_recuperacion):
    encabezado, claro = cifrado.abrir_genesis_sin_firma(entrada, negocio, llave_de)
    primero = json.loads(claro)["equipos"][0]
    genesis = json.loads(claro)
    sello = cifrado.sello_recuperacion(llave_recuperacion, negocio, bytes.fromhex(primero["pub_firma"]))
    if not hmac.compare_digest(sello, bytes.fromhex(genesis["sello_recuperacion"])) or encabezado.equipo != bytes.fromhex(primero["id"]):
        raise CentralMintio("El inicio de la cadena no corresponde a la hoja de recuperación.")
    return encabezado, primero


def recuperar(central, negocio, llave_recuperacion):
    """Sin ningún equipo: verifica toda la cadena con la hoja impresa y devuelve (foto, datos a aplicar, seq, cabeza)."""
    llaves, equipos = {}, {}
    llave_de = _llave_de_recuperacion(llaves, cifrado.recuperacion_privada(llave_recuperacion), negocio)
    entradas = central.entradas(1)
    if not entradas:
        raise CentralMintio("Central no tiene entradas de este negocio.")
    encabezado, primero = _verificar_inicio(entradas[0], negocio, llave_de, llave_recuperacion)
    equipos[encabezado.equipo] = [bytes.fromhex(primero["pub_firma"]), 1, None]

    def firma_de(equipo_id, seq):
        dato = equipos.get(equipo_id)
        return dato[0] if dato and dato[1] <= seq and (dato[2] is None or seq <= dato[2]) else None

    previo, datos = cifrado.PREVIO_INICIAL, []
    for seq, entrada in enumerate(entradas, start=1):
        enc, _, claro = cifrado.abrir_entrada(entrada, negocio, seq, previo, firma_de, llave_de)
        if enc.tipo == cifrado.ALTA:
            nuevo = json.loads(claro)["equipo"]
            equipos[bytes.fromhex(nuevo["id"])] = [bytes.fromhex(nuevo["pub_firma"]), seq + 1, None]
        elif enc.tipo == cifrado.BAJA:
            equipos[bytes.fromhex(json.loads(claro)["quita"])][2] = seq - 1
        elif enc.tipo == cifrado.DATOS:
            datos.append((seq, claro))
        previo = cifrado.huella(entrada)
    fila = central.ultima_foto(len(entradas))
    if fila is None:
        raise CentralMintio("Central no tiene ninguna foto del negocio.")
    cabeza_foto = cifrado.huella(entradas[fila[0] - 1])
    foto = cifrado.abrir_foto(fila[1], negocio, firma_de, llave_de, fila[0], cabeza_foto)
    return foto, [claro for seq, claro in datos if seq > fila[0]], len(entradas), previo
