#!/usr/bin/env bash
set -euo pipefail

NOMBRE_PREDETERMINADO="Aries"
SECUNDARIO_PREDETERMINADO="logariasmoús"

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MAC="$RAIZ/mac"
SALIDA="$RAIZ/build/mac"
DESCARGAS="$SALIDA/descargas"
PAQUETE="$SALIDA/Aries.app"
CONTENIDO="$PAQUETE/Contents"
RECURSOS="$CONTENIDO/Resources"
LICENCIAS="$RECURSOS/licencias"
PYTHON_DIR="$RECURSOS/python"
PY="$PYTHON_DIR/bin/python3"
SITIO="$PYTHON_DIR/lib/python3.12/site-packages"
APP="$RECURSOS/app"
LANZADOR="$RECURSOS/lanzador/lanzador_mac.py"
INSTANCIA_PRUEBA="$SALIDA/instancia-de-prueba"

paso() { printf '==> %s\n' "$*"; }

fallar() {
  printf '::error::%s\n' "$*" >&2
  exit 1
}

silencioso() {
  local salida
  salida="$("$@" 2>&1)" || {
    printf '%s\n' "$salida" | tail -n 40 >&2
    return 1
  }
}

python_empaquetado() {
  env -i HOME="$HOME" PATH=/usr/bin:/bin LANG=es_MX.UTF-8 "$PY" -E -s -B -X utf8 "$@"
}

lanzar() {
  env -i HOME="$HOME" PATH=/usr/bin:/bin LANG=es_MX.UTF-8 COBRO_INSTANCIA="$INSTANCIA_PRUEBA" "$PY" -E -s -B -X utf8 "$LANZADOR" "$@"
}

dependencia_de_python() { plutil -extract "python.$1" raw -o - "$MAC/dependencias.json"; }

sha256_de() { shasum -a 256 "$1" | awk '{print $1}'; }

nombres_fijados() {
  grep -E '^[A-Za-z0-9]' "$1" | sed -E 's/[[:space:]]*\\?$//' | tr -d '\r' | tr 'A-Z_' 'a-z-' | sort
}

comprobar_entorno() {
  [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || fallar "Este guion solo corre en un Mac con chip Apple."
  VERSION="$(tr -d '[:space:]' < "$RAIZ/VERSION")"
  [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fallar "VERSION no es válida: '$VERSION'"
  [ -f "$LANZADOR_ORIGEN" ] || fallar "Falta $LANZADOR_ORIGEN."
  [ -f "$MAC/Recursos/puente.js" ] || fallar "Falta $MAC/Recursos/puente.js."
}

descargar_python() {
  local url sha256 archivo calculado
  url="$(dependencia_de_python url)"
  sha256="$(dependencia_de_python sha256)"
  [[ "$url" == https://* ]] || fallar "La URL de Python no es https: $url"
  mkdir -p "$DESCARGAS"
  archivo="$DESCARGAS/python.tar.gz"
  paso "Descargando Python $(dependencia_de_python version) ($(dependencia_de_python publicacion))"
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --output "$archivo" "$url"
  calculado="$(sha256_de "$archivo")"
  [[ "$sha256" =~ ^[0-9a-f]{64}$ ]] || fallar "dependencias.json no trae un SHA-256 válido de Python. SHA-256 calculado: $calculado"
  if [ "$calculado" != "$sha256" ]; then
    rm -f "$archivo"
    fallar "El SHA-256 de Python no coincide: esperado $sha256, calculado $calculado. Se borró la descarga."
  fi
  paso "SHA-256 verificado de Python ($calculado)"
  PYTHON_ARCHIVO="$archivo"
}

extraer_python() {
  mkdir -p "$RECURSOS"
  tar -xzf "$PYTHON_ARCHIVO" -C "$RECURSOS"
  [ -x "$PY" ] || fallar "El archivo de Python no trae bin/python3."
}

leer_marca() {
  local marca
  if [ ! -f "$RAIZ/nucleo/marca.py" ]; then
    NOMBRE="$NOMBRE_PREDETERMINADO"
    SECUNDARIO="$SECUNDARIO_PREDETERMINADO"
    NOMBRE_EN_VERSION="Ariasmos"
    return
  fi
  marca="$(python_empaquetado -I - "$RAIZ/nucleo/marca.py" <<'PY'
import ast
import sys

valores = {}
for nodo in ast.parse(open(sys.argv[1], encoding="utf-8").read()).body:
    if isinstance(nodo, ast.Assign) and isinstance(nodo.value, ast.Constant) and isinstance(nodo.value.value, str):
        for destino in nodo.targets:
            if isinstance(destino, ast.Name):
                valores[destino.id] = nodo.value.value
print(valores["NOMBRE"])
print(valores["NOMBRE_SECUNDARIO"])
PY
)"
  NOMBRE="${marca%%$'\n'*}"
  SECUNDARIO="${marca#*$'\n'}"
  NOMBRE_EN_VERSION="$NOMBRE"
}

comprobar_requisitos() {
  [ -n "$NOMBRE" ] && [ -n "$SECUNDARIO" ] || fallar "nucleo/marca.py no trae NOMBRE y NOMBRE_SECUNDARIO."
  if ! diff <(nombres_fijados "$RAIZ/requirements.txt") <(nombres_fijados "$MAC/requisitos-mac.txt") > /dev/null; then
    fallar "mac/requisitos-mac.txt no cuadra con requirements.txt (nombre==versión)."
  fi
}

instalar_ruedas() {
  "$PY" -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --require-hashes --no-deps -r "$MAC/requisitos-mac.txt"
  rm -rf "$SITIO"/pip "$SITIO"/pip-*.dist-info "$PYTHON_DIR"/bin/pip*
}

copiar_codigo() {
  mkdir -p "$2"
  tar -C "$1" --exclude='__pycache__' --exclude='.pytest_cache' --exclude='.DS_Store' --exclude='*.pyc' --exclude='*.sqlite3*' --exclude='*.log' -cf - . | tar -C "$2" -xf -
}

copiar_codigo_de_la_aplicacion() {
  local carpeta archivo
  for carpeta in sistema nucleo datos plantillas; do
    copiar_codigo "$RAIZ/$carpeta" "$APP/$carpeta"
  done
  for archivo in VERSION LICENSE; do
    cp "$RAIZ/$archivo" "$APP/$archivo"
  done
}

copiar_licencias() {
  local archivo relativa
  mkdir -p "$LICENCIAS"
  cp "$RAIZ/LICENSE" "$LICENCIAS/LICENSE"
  cp "$PYTHON_DIR/lib/python3.12/LICENSE.txt" "$LICENCIAS/python-LICENSE"
  cp "$RAIZ"/escritorio/Ariasmos/Recursos/fuentes/LICENCIA-*.txt "$LICENCIAS/"
  while IFS= read -r -d '' archivo; do
    relativa="${archivo#"$SITIO"/}"
    mkdir -p "$LICENCIAS/ruedas/$(dirname "$relativa")"
    cp "$archivo" "$LICENCIAS/ruedas/$relativa"
  done < <(find "$SITIO" -path '*.dist-info/*' -type f \( -iname 'LICEN[CS]E*' -o -iname 'COPYING*' -o -iname 'NOTICE*' -o -iname 'AUTHORS*' \) -print0)
}

comprobar_con_el_lanzador() {
  local importaciones mostrada
  importaciones="import django, argon2, waitress, reportlab, PIL, pypdf, pypdfium2, segno, cryptography, openpyxl, charset_normalizer, tzdata, sqlite3, ssl, zoneinfo; zoneinfo.ZoneInfo('America/Mexico_City'); print('ok')"
  silencioso python_empaquetado -c "$importaciones" || fallar "Falló la importación de las dependencias."
  mostrada="$(lanzar manage version)"
  [ "$mostrada" = "$NOMBRE_EN_VERSION $VERSION" ] || fallar "manage version mostró '$mostrada' y se esperaba '$NOMBRE_EN_VERSION $VERSION'."
  trap 'rm -rf "$INSTANCIA_PRUEBA"' EXIT
  silencioso lanzar manage inicializar --sin-https || fallar "Falló manage inicializar."
  silencioso lanzar manage migrate --noinput || fallar "Falló manage migrate."
  silencioso lanzar manage check || fallar "Falló manage check."
  rm -rf "$INSTANCIA_PRUEBA"
  trap - EXIT
}

compilar_swift() {
  local bin
  swift build -c release --arch arm64 --package-path "$MAC"
  bin="$(swift build -c release --arch arm64 --package-path "$MAC" --show-bin-path)"
  [ "$(lipo -archs "$bin/Aries")" = arm64 ] || fallar "El ejecutable de Aries no es solo arm64."
  EJECUTABLE="$bin/Aries"
}

escribir_info_plist() {
  python_empaquetado -I - "$MAC/Recursos/Info.plist.plantilla" "$CONTENIDO/Info.plist" "$NOMBRE" "$SECUNDARIO" "$VERSION" <<'PY'
import plistlib
import sys

plantilla, destino, nombre, secundario, version = sys.argv[1:6]
cambios = {"@NOMBRE@": nombre, "@NOMBRE_SECUNDARIO@": secundario, "@VERSION@": version}


def sustituir(valor):
    for marca, texto in cambios.items():
        valor = valor.replace(marca, texto)
    return valor


with open(plantilla, "rb") as entrada:
    datos = plistlib.load(entrada)
datos = {llave: sustituir(valor) if isinstance(valor, str) else valor for llave, valor in datos.items()}
with open(destino, "wb") as salida:
    plistlib.dump(datos, salida)
PY
  plutil -lint "$CONTENIDO/Info.plist" > /dev/null
}

crear_icono() {
  local trabajo="$SALIDA/icono" iconos="$SALIDA/icono/Aries.iconset" tamano
  mkdir -p "$iconos"
  python_empaquetado -I - "$RAIZ/instalacion/ariasmos.ico" "$trabajo/256.png" <<'PY'
import sys

from PIL import Image

Image.open(sys.argv[1]).ico.getimage((256, 256)).save(sys.argv[2])
PY
  for tamano in 16 32 128 256 512; do
    sips -z "$tamano" "$tamano" "$trabajo/256.png" --out "$iconos/icon_${tamano}x${tamano}.png" > /dev/null
    sips -z "$((tamano * 2))" "$((tamano * 2))" "$trabajo/256.png" --out "$iconos/icon_${tamano}x${tamano}@2x.png" > /dev/null
  done
  iconutil -c icns "$iconos" -o "$RECURSOS/Aries.icns"
  rm -rf "$trabajo"
}

armar_paquete() {
  mkdir -p "$CONTENIDO/MacOS" "$RECURSOS/fuentes" "$RECURSOS/lanzador"
  cp "$EJECUTABLE" "$CONTENIDO/MacOS/Aries"
  cp "$MAC/Recursos/puente.js" "$RECURSOS/puente.js"
  cp "$RAIZ/sistema/estaticos/marca/escena-vasija.jpg" "$RECURSOS/escena-vasija.jpg"
  cp "$RAIZ"/escritorio/Ariasmos/Recursos/fuentes/*.ttf "$RECURSOS/fuentes/"
  cp "$LANZADOR_ORIGEN" "$LANZADOR"
  escribir_info_plist
  crear_icono
}

firmar_paquete() {
  local archivo
  xattr -cr "$PAQUETE"
  while IFS= read -r archivo; do
    codesign --force --sign - --timestamp=none "$archivo"
  done < <(find "$RECURSOS" -type f -print0 | xargs -0 file --mime-type | sed -n 's/: application\/x-mach-binary$//p')
  codesign --force --sign - --timestamp=none "$PAQUETE"
  codesign --verify --deep --strict "$PAQUETE"
}

comprobar_sin_datos() {
  local sobrantes
  sobrantes="$(find "$PAQUETE" \( -name '*.sqlite3*' -o -name configuracion.json -o -name instancia \) -print)"
  [ -z "$sobrantes" ] || fallar "El paquete contiene lo que no debe llevar: $sobrantes"
}

crear_dmg() {
  local contenido="$SALIDA/dmg" dmg="$SALIDA/Aries-$VERSION-mac.dmg"
  mkdir -p "$contenido"
  ditto "$PAQUETE" "$contenido/Aries.app"
  ln -s /Applications "$contenido/Applications"
  hdiutil create -volname "$NOMBRE" -srcfolder "$contenido" -format UDZO -ov "$dmg" > /dev/null
  (cd "$SALIDA" && shasum -a 256 "Aries-$VERSION-mac.dmg" > "Aries-$VERSION-mac.dmg.sha256")
  rm -rf "$contenido"
  cat "$dmg.sha256"
}

LANZADOR_ORIGEN="$MAC/Recursos/lanzador_mac.py"

paso "Comprobando el entorno"
comprobar_entorno
rm -rf "$SALIDA"
mkdir -p "$SALIDA"

paso "Python fijado"
descargar_python
extraer_python
leer_marca
comprobar_requisitos
paso "Construyendo $NOMBRE $VERSION"

paso "Dependencias (solo ruedas binarias, verificadas por SHA-256)"
instalar_ruedas

paso "Código de la aplicación y licencias"
copiar_codigo_de_la_aplicacion
copiar_licencias

paso "Precompilando el código de Python"
python_empaquetado -m compileall -q -f --invalidation-mode unchecked-hash "$APP" "$SITIO"

paso "Comprobando el paquete con el Python empaquetado"
mkdir -p "$(dirname "$LANZADOR")"
cp "$LANZADOR_ORIGEN" "$LANZADOR"
comprobar_con_el_lanzador

paso "Compilando Aries (arm64)"
compilar_swift

paso "Armando Aries.app"
armar_paquete

paso "Firmando (ad hoc)"
firmar_paquete

paso "Revisando que no lleve datos"
comprobar_sin_datos

paso "Creando el .dmg"
crear_dmg

paso "Listo: $SALIDA"
