#!/usr/bin/env bash
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PAQUETE="$RAIZ/build/mac/Aries.app"
RECURSOS="$PAQUETE/Contents/Resources"
EJECUTABLE="$PAQUETE/Contents/MacOS/Aries"
PY="$RECURSOS/python/bin/python3"
LANZADOR="$RECURSOS/lanzador/lanzador_mac.py"
VERSION="$(tr -d '[:space:]' < "$RAIZ/VERSION")"
PUERTO_HTTPS=8443
SECRETO="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
TEMPORAL="$(mktemp -d)"
PID_SERVIDOR=""
PID_HTTPS=""

paso() { printf '==> %s\n' "$*"; }

fallar() {
  printf '::error::%s\n' "$*" >&2
  exit 1
}

limpiar() {
  exec 3>&-
  [ -z "$PID_SERVIDOR" ] || kill "$PID_SERVIDOR" 2> /dev/null || true
  [ -z "$PID_HTTPS" ] || kill "$PID_HTTPS" 2> /dev/null || true
  rm -rf "$TEMPORAL"
}
trap limpiar EXIT

lanzar() {
  env -i HOME="$HOME" PATH=/usr/bin:/bin LANG=es_MX.UTF-8 COBRO_INSTANCIA="$INSTANCIA" "$PY" -E -s -B -X utf8 "$LANZADOR" "$@"
}

esperar_igual() {
  [ "$2" = "$3" ] || fallar "$1: se esperaba $3 y fue $2."
}

correr_con_limite() {
  local limite="$1" pid vigia codigo=0
  shift
  "$@" > /dev/null 2>&1 &
  pid=$!
  ( sleep "$limite"; kill -9 "$pid" ) > /dev/null 2>&1 &
  vigia=$!
  wait "$pid" || codigo=$?
  kill "$vigia" > /dev/null 2>&1 || true
  return "$codigo"
}

codigo_http() {
  curl --silent --output /dev/null --max-time 10 --write-out '%{http_code}' "$@"
}

esperar_listo() {
  local puerto
  for _ in $(seq 1 120); do
    puerto="$(sed -n 's/^LISTO \([0-9]*\)$/\1/p' "$TEMPORAL/servidor.salida")"
    if [ -n "$puerto" ]; then
      PUERTO="$puerto"
      return
    fi
    sleep 0.5
  done
  cat "$TEMPORAL/servidor.salida" >&2
  fallar "El servidor del lanzador no dijo LISTO."
}

probar_lanzador() {
  INSTANCIA="$TEMPORAL/instancia"
  paso "Lanzador: instancia temporal"
  lanzar manage inicializar --sin-https > /dev/null
  lanzar manage migrate --noinput > /dev/null

  paso "Lanzador: servidor con secreto por la entrada"
  mkfifo "$TEMPORAL/entrada"
  env -i HOME="$HOME" PATH=/usr/bin:/bin LANG=es_MX.UTF-8 COBRO_INSTANCIA="$INSTANCIA" "$PY" -E -s -B -X utf8 "$LANZADOR" servidor < "$TEMPORAL/entrada" > "$TEMPORAL/servidor.salida" 2>&1 &
  PID_SERVIDOR=$!
  exec 3> "$TEMPORAL/entrada"
  printf '%s\n' "$SECRETO" >&3
  esperar_listo

  local base="http://127.0.0.1:$PUERTO/" codigo
  esperar_igual "Sin cookie" "$(codigo_http "$base")" 403
  esperar_igual "Cookie errónea" "$(codigo_http --cookie 'aries_arranque=0000' "$base")" 403
  esperar_igual "Otro Host" "$(codigo_http --cookie "aries_arranque=$SECRETO" --header "Host: otro:$PUERTO" "$base")" 403
  codigo="$(codigo_http --cookie "aries_arranque=$SECRETO" --header 'X-Forwarded-For: 203.0.113.9' "${base}asistente/")"
  [ "$codigo" != 403 ] || fallar "La cookie correcta recibió 403."

  paso "Lanzador: X-Forwarded-For no llega a Django"
  local ips
  ips="$(lanzar manage shell -c "from cuentas.models import Dispositivo; print(sorted(Dispositivo.objects.values_list('ip', flat=True)))")"
  case "$ips" in
    *203.0.113.9*) fallar "Django recibió X-Forwarded-For: $ips" ;;
    *127.0.0.1*) ;;
    *) fallar "No se registró el dispositivo de prueba: $ips" ;;
  esac

  paso "Lanzador: cerrar la entrada termina el servidor"
  exec 3>&-
  for _ in $(seq 1 50); do
    kill -0 "$PID_SERVIDOR" 2> /dev/null || break
    sleep 0.1
  done
  ! kill -0 "$PID_SERVIDOR" 2> /dev/null || fallar "El servidor siguió vivo 5 s después de cerrar su entrada."
  PID_SERVIDOR=""
}

probar_aplicacion_completa() {
  local datos="$TEMPORAL/datos" codigo=0
  paso "App completa: arranque de verificación"
  correr_con_limite 200 "$EJECUTABLE" --verificar --modo completo --datos "$datos" || codigo=$?
  esperar_igual "Aries --verificar (completo)" "$codigo" 0
  ! pgrep -f lanzador_mac.py > /dev/null || fallar "Quedó un lanzador_mac.py vivo."
  esperar_igual "Permisos de la carpeta de datos" "$(stat -f '%Lp' "$datos")" 700
  esperar_igual "Permisos de configuracion.json" "$(stat -f '%Lp' "$datos/instancia/configuracion.json")" 600
  esperar_igual "version-datos" "$(tr -d '[:space:]' < "$datos/version-datos")" "$VERSION"

  paso "App completa: datos de una versión más nueva"
  printf '99.0.0\n' > "$datos/version-datos"
  codigo=0
  correr_con_limite 200 "$EJECUTABLE" --verificar --modo completo --datos "$datos" || codigo=$?
  esperar_igual "Aries --verificar con datos más nuevos" "$codigo" 11
}

iniciar_servidor_https() {
  local carpeta="$TEMPORAL/https"
  mkdir -p "$carpeta"
  openssl req -x509 -newkey rsa:2048 -nodes -keyout "$carpeta/llave.pem" -out "$carpeta/certificado.pem" -days 2 -subj '/CN=127.0.0.1' > /dev/null 2>&1
  HUELLA="$(openssl x509 -in "$carpeta/certificado.pem" -outform DER | shasum -a 256 | awk '{print toupper($1)}')"
  case "$HUELLA" in
    A*) HUELLA_OTRA="B${HUELLA#?}" ;;
    *) HUELLA_OTRA="A${HUELLA#?}" ;;
  esac
  cat > "$carpeta/servidor.py" <<'PY'
import http.server
import ssl
import sys


class Manejador(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        cuerpo = b"<!doctype html><title>prueba</title><p>ok</p>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *argumentos):
        pass


puerto, certificado, llave = int(sys.argv[1]), sys.argv[2], sys.argv[3]
servidor = http.server.ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
contexto.load_cert_chain(certificado, llave)
servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True)
servidor.serve_forever()
PY
  "$PY" -I "$carpeta/servidor.py" "$PUERTO_HTTPS" "$carpeta/certificado.pem" "$carpeta/llave.pem" > "$carpeta/salida" 2>&1 &
  PID_HTTPS=$!
  for _ in $(seq 1 40); do
    curl --silent --insecure --output /dev/null --max-time 2 "https://127.0.0.1:$PUERTO_HTTPS/" && return
    sleep 0.25
  done
  cat "$carpeta/salida" >&2
  fallar "El servidor HTTPS de prueba no arrancó."
}

verificar_ventana() {
  local nombre="$1" esperado="$2" contenido="$3" carpeta="$TEMPORAL/ventana-$1" codigo=0
  mkdir -m 700 "$carpeta"
  (umask 077; printf '%s' "$contenido" > "$carpeta/conexion.json")
  correr_con_limite 200 "$EJECUTABLE" --verificar --modo ventana --datos "$carpeta" || codigo=$?
  esperar_igual "Modo ventana ($nombre)" "$codigo" "$esperado"
}

conexion_de() {
  printf '{"producto": "ariasmos", "formato": 1, "direccion": "127.0.0.1", "puerto": %s, "huella": "%s"}\n' "$PUERTO_HTTPS" "$1"
}

probar_ventana() {
  paso "App ventana: servidor HTTPS autofirmado"
  iniciar_servidor_https
  verificar_ventana correcta 0 "$(conexion_de "$HUELLA")"
  verificar_ventana huella-distinta 5 "$(conexion_de "$HUELLA_OTRA")"
  verificar_ventana archivo-grande 2 "$(head -c 3000 /dev/zero | tr '\0' ' ')"
  verificar_ventana campo-repetido 2 "$(printf '{"producto": "ariasmos", "formato": 1, "direccion": "127.0.0.1", "puerto": %s, "huella": "%s", "huella": "%s"}\n' "$PUERTO_HTTPS" "$HUELLA" "$HUELLA")"
  kill "$PID_HTTPS"
  wait "$PID_HTTPS" 2> /dev/null || true
  PID_HTTPS=""
  verificar_ventana sin-servidor 4 "$(conexion_de "$HUELLA")"
}

[ -d "$PAQUETE" ] || fallar "Falta $PAQUETE: corre mac/construir.sh antes."

probar_lanzador
probar_aplicacion_completa
probar_ventana
paso "Prueba de humo correcta"
