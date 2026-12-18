# Guía de Ariasmos Central

Ariasmos Central es el servidor aparte que da de alta a tus clientes, les entrega un código de activación y les emite la licencia. Todo se hace con comandos, sin pantallas. Los comandos se corren en el servidor donde corra Central, desde la carpeta `central`.

## Ponerlo en marcha

1. Instala lo que pide `central/requirements.txt`.
2. Prepara Central en una carpeta propia (la llave privada vive ahí; guárdala y respáldala como un secreto):

   ```
   python manage.py inicializar_central --carpeta <carpeta>
   ```

   Crea la configuración, la base de datos y el par de llaves. Al final imprime la **llave pública**.
3. Copia esa llave pública dentro de la lista `licencias` del archivo `sistema/licencias/llaves.json` del programa que entregas. Mientras esa lista esté vacía, el programa funciona sin licencia.
4. Antes de los demás comandos, avisa dónde está la carpeta: pon su ruta en la variable de entorno `CENTRAL_INSTANCIA`.

Central no confía en ningún proxy de forma predeterminada. Si pones un proxy delante (por ejemplo para el HTTPS), agrega su dirección a `proxies_confiables` en el `configuracion.json` de la carpeta de Central; si no, todas las peticiones parecerán venir de él y compartirán el mismo límite de rechazos.

Si la configuración está dañada o la ruta de la llave no apunta a un archivo de llave válido, se detiene con un aviso y no crea llaves.

Si corres `inicializar_central` otra vez sobre la misma carpeta, no cambia la configuración ni las llaves (solo agrega los datos de mensajes que falten, ver la guía de WhatsApp) y vuelve a imprimir la llave pública. Si la configuración existe pero falta el archivo de la llave, se detiene con un aviso y no crea una llave nueva (recupérala de tu respaldo).

### Hilos de waitress

Con los datos compartidos entre computadoras, cada computadora enlazada mantiene una conexión abierta con Central para recibir avisos, y cada una ocupa un hilo de waitress mientras dure. El servicio de Central debe arrancar con `--threads=32` (8 para las peticiones normales y 24 para los avisos, que es el ajuste `avisos_maximo`). Los turnos de guardado también viven en la memoria de Central: hasta 6 de los 8 hilos de trabajo pueden estar esperando un turno (ajuste `turnos_maximo`), así que no se sube ese ajuste sin subir antes `--threads`. Central tiene que correr en un solo proceso de waitress: los avisos viven en su memoria. Si hay un proxy delante, no debe guardar las respuestas del tipo `text/event-stream` ni cortarlas por inactividad antes de 30 segundos.

## El atajo `central` y cómo actualizar

`central/central` es un atajo para no escribir la ruta completa. Se instala una vez en el servidor:

```
echo 'alias central="$HOME/ariasmos/central/central"' >> ~/.bashrc
source ~/.bashrc
```

Con él, `central <comando>` corre cualquier comando de esta guía (`central negocios`, `central peek …`) y `central update` actualiza Central en cinco pasos: respalda la base en `~/respaldos`, baja el código nuevo, instala las librerías, aplica los cambios de la base sin tocar las llaves y reinicia el servicio (pide la contraseña de `sudo` si hace falta). Si no había nada nuevo, lo dice y no reinicia; `central update --forzar` repite los pasos de todos modos. Si el servicio no arranca, avisa y dice dónde quedó el respaldo. Usa `~/venv-central/bin/python` y el servicio `central`; se cambian con las variables `CENTRAL_PYTHON` y `CENTRAL_SERVICIO`.

## Dar de alta un negocio

```
python manage.py negocio_nuevo --nombre "Nombre del negocio" --contacto "Quien lo atiende" --instalaciones 1
```

Imprime el identificador del negocio y lo anota en `Licencias_en_alta.txt` (ver abajo). `--instalaciones` es cuántos equipos puede activar con licencia (computadoras principales). `--equipos` (opcional) es cuántas computadoras puede usar el negocio en total, la principal incluida; sin decirlo vale el ajuste `equipos_base` (3) y no puede pasar de `equipos_maximo` (4). Para ver a todos: `python manage.py negocios` (pago, equipos, última renovación y versión).

**Atajo `last_id`.** En `registrar_pago` y `codigo_activacion` puedes escribir `last_id` en lugar del identificador: Central usa el último negocio dado de alta. Solo funciona si ese alta tiene menos de 24 horas; si no, se niega y te muestra el identificador para que lo escribas.

```
python manage.py registrar_pago last_id --hasta 2027-12-31
python manage.py codigo_activacion last_id
```

## Ver los datos de un negocio

```
python manage.py peek "Infinite College"
python manage.py peek "Infinite College" huella
```

Busca el negocio por su nombre (sin importar mayúsculas, o solo una parte si no hay otro parecido), por su identificador o con `last_id`. Sin el segundo dato muestra todo: identificador, llave pública, último código (sacado de la base de Central) y si ya se usó o venció, pago, cupo y un renglón por equipo (`Nombre | huella | activada | en uso | renovó …`). Con `id`, `llave`, `licencia`, `pago` o `huella` muestra solo eso, listo para copiar. Si el nombre coincide con varios negocios, los lista y te pide el nombre completo. Con `enlace` muestra solo el estado de los datos compartidos entre computadoras (ver abajo); en la ficha completa ese renglón sale solo si el negocio ya tiene enlace. Con `todos` en lugar del nombre muestra lo mismo de todos los negocios: `peek todos huella` lista todos los equipos, uno por renglón; `peek todos pago` el pago de cada uno.

## Cambiar los datos de un negocio

```
python manage.py manage "Infinite College" --cupo 3
python manage.py manage "Infinite College" --nombre "Infinite Kids College" --contacto "Dirección"
python manage.py manage "Infinite College" --plan base
python manage.py manage "Infinite College" --equipos 4
```

Busca el negocio igual que `peek`. Las opciones son las mismas palabras que en `negocio_nuevo` (salvo `--cupo`, que allá se llama `--instalaciones`) y se pueden combinar: si una falla, no se cambia ninguna. `--cupo` es cuántos equipos puede tener con licencia: no puede quedar por debajo de los que ya están en uso (cancela alguno primero). `--nombre` no puede repetir el de otro negocio. `--equipos` es cuántas computadoras puede usar el negocio en total (de 1 al máximo); no es lo mismo que `--cupo`, que cuenta las instalaciones con licencia, es decir, las computadoras principales. El plan y las computadoras nuevas le llegan al programa del cliente en su siguiente renovación; el programa no expulsa las computadoras que ya estaban aprobadas, solo impide aprobar otra por encima del tope. `peek … pago` muestra el tope como `computadoras hasta N`. Cada cambio queda en la bitácora de Central con el valor de antes y el de después.

## Sacar un código de activación

```
python manage.py codigo_activacion <identificador>
```

El código se muestra una sola vez y vence a los 7 días. Central lo guarda cifrado en su base (con la misma clave que protege los tokens de Twilio), así que `peek` lo puede mostrar después. Además, cada vez que das de alta un negocio o sacas un código, Central reescribe desde su base el archivo `Licencias_en_alta.txt` de su carpeta: un renglón por negocio con su nombre, identificador, llave pública y último código (`Nombre: [ID: …, llave_pública: …, licencia: …]`). Es solo una copia para tu control: si se borra, no se pierde nada. Solo lo puede leer el usuario del servidor y lleva códigos sin cifrar; no lo compartas mientras no venzan. Los códigos sacados antes de este cambio aparecen como «sacado antes del 03/12/2026», porque de ellos Central solo guardó una huella.

## Registrar un pago

```
python manage.py registrar_pago <identificador> --hasta 2027-01-31
```

La licencia del cliente se renueva sola mientras la fecha de pago no haya pasado. Si no hay pago al corriente, el programa sigue funcionando hasta que termine el plazo de gracia y después queda solo para consultar.

## Cancelar una licencia

```
python manage.py revocar <identificador>
python manage.py revocar <identificador> --instalacion <huella>
python manage.py revocar <identificador> --deshacer
```

Sin `--instalacion` se cancela todo el negocio; con ella, un solo equipo. `--deshacer` restablece lo cancelado; si el negocio ya tiene activados todos los equipos que permite, no restablece un equipo y avisa (cancela otro equipo primero). El programa del cliente se entera en su siguiente renovación automática y queda en solo consulta: se puede ver, descargar y respaldar, pero no registrar cobros.

## Activar el programa del cliente

En el `configuracion.json` de la instancia del programa, la clave `central` lleva la dirección `https://` de Central. Después, en el equipo del cliente, con el código que sacaste:

```
python manage.py licencia_activar XXXXX-XXXXX-XXXXX-XXXXX
python manage.py licencia_estado
```

El primero activa la licencia; el segundo cuenta en palabras llanas cómo está. El programa da 14 días desde su primer arranque para activarlo. Después se renueva solo, cada vez que puede hablar con Central.

## Datos compartidos entre computadoras

Un negocio puede usar varias computadoras con los mismos datos. Central solo guarda copias cifradas: no tiene llaves ni puede leer nada. El cupo lo fijan dos números del negocio: `--cupo` (cuántas instalaciones con licencia) y `--equipos` (cuántas computadoras comparten datos, de 1 al máximo). Para sumar una computadora hacen falta las dos cosas: licencia activada y lugar en `--equipos`.

```
python manage.py peek "Infinite College" enlace
```

Muestra, sin abrir nada, la última entrada guardada y su huella corta, cuántas entradas y megas hay, las copias completas guardadas y las computadoras admitidas con la fecha en que entraron (`sin enlace` si todavía no comparte). La huella corta debe coincidir con la que muestra el programa en cada computadora cuando está al día.

Los ajustes `minutos_enlace` (vida de un código de enlace, 10 por omisión) y `avisos_maximo` (conexiones de avisos a la vez, 24) se guardan como los demás ajustes de Central.

Para volver a empezar un negocio de pruebas, o si se perdieron todas las computadoras y la hoja de recuperación:

```
python manage.py enlace_borrar "Infinite College"
python manage.py enlace_borrar "Infinite College" --confirmar
```

Sin `--confirmar` solo muestra lo que borraría y termina con error; con él borra el enlace y todo lo suyo (entradas, copias, archivos y computadoras admitidas) y lo anota en la bitácora. No cancela licencias. Las computadoras que sigan conectadas dejan de poder usarlo. Este comando corre en otro proceso y no cierra las conexiones de avisos que ya estén abiertas: después de usarlo hay que reiniciar Central (`sudo systemctl restart central`, o el nombre que tenga el servicio).

## Si el reloj de un equipo está mal

El programa lleva su propia cuenta del tiempo, así que atrasar el reloj del equipo no alarga la licencia. Si un reloj mal puesto hace que Central rechace una renovación, el programa reintenta una vez con la hora de Central. Cada renovación correcta vuelve a poner la cuenta en la hora de Central.
