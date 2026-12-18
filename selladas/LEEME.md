# Pruebas selladas — fase 1a (licencias)

Pruebas de ataque escritas contra `contrato-1a.md` antes de construir la fase: una por cada uno de los 10 ataques de la sección 4.
`producto/` cubre los ataques 1–5 y la mitad del 7 en el programa; `central/` cubre la otra mitad del 7 y los ataques 6–10 en Ariasmos Central.
No se modifican para que pasen: si una falla, se corrige el código o se reporta el hueco del contrato.
Las llaves de prueba se generan al vuelo; no hay secretos ni datos reales.

    python -m pytest -q selladas/producto
    python -m pytest -q --ds=proyecto_central.ajustes_pruebas selladas/central

## Cambios a pruebas selladas

- 23 nov 2026, vuelta 3. Lo ordenó el arquitecto, con autorización de Máximo para la vuelta 3 (contrato, 9.1).
- `central/test_central.py` (`test_sin_pago_o_revocado_central_no_emite`): las tres aserciones `== {"resultado": "pago_pendiente"}` pasan a exigir claves exactas `{"resultado", "acuse"}` con acuse válido de Central (ayuda nueva `pago_pendiente`).
- `central/test_vuelta2_central.py`: lo mismo en la activación repetida sin pago y en `test_renovada_y_activada_traen_acuse_de_central`; ahí `revocada` pasa de `{"resultado", "documento"}` a `{"resultado", "documento", "acuse"}`, con el documento abriendo como revocación y el acuse como acuse.
- Motivo: sin la hora firmada de Central en esas respuestas, un cliente que no paga y manipula su reloj nunca es corregido.

- 26 nov 2026, fase 17. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `configurador/test_configurador.py`: los envíos de importes por grupo llevan también el «Precio general» (`importe_<concepto>`) y se espera que quede en `ConceptoCobro.importe_centavos`. Motivo: el ataque mostró que sin precio general quien no tiene grupo, o cuya casilla quedó vacía, recibía cargos de $0; el diseño cambió (vuelta 2, H2). Lo que comprueban las pruebas (casillas inválidas no guardan nada, ajenas se ignoran, tarifas exactas) no cambió.
- `fase13/test_ver_ingresos.py` (`test_7_…`): la migración de WhatsApp (14a) agrega `enviar_whatsapp` a los papeles que registran pagos en efectivo; la prueba migra hasta la última migración y ahora lo cuenta. Lo que comprueba de `ver_ingresos` no cambió.

- 3 dic 2026, fase 18b. Lo ordenó el arquitecto tras el ataque; Máximo lo ve en el PR.
- `asistente/test_enter_y_autenticador.py` y `configurador/test_configurador.py`: la lista de pasos lleva `credito` entre `conceptos` y `pago`, y lo que antes esperaba llegar a `pago` después de `conceptos` ahora espera `credito`. Motivo: el paso «Crédito y adeudos» que Máximo aprobó. Lo que comprueban (Enter hace la acción principal, orden de punta a punta, importes por grupo) no cambió.
- `configurador/test_configurador.py` (`test_cambiar_a_no_borra_las_tarifas_guardadas`): al pasar a «no uso grupos» ahora se exige que el primer envío no borre ningún precio y que solo con `confirmar_borrado=1` se borren. Motivo: el aviso antes de borrar precios (contrato 18b, secciones 5 y 8). La prueba quedó más estricta.
- `fase13/test_ver_ingresos.py` (`test_7_…`): la comparación de permisos se hace solo sobre los permisos que existían antes de la fase 13 (leídos del estado de las migraciones) más `ver_ingresos`. Motivo: cada fase que agrega permisos (18b: `registrar_transferencias`) rompía la igualdad exacta sin que cambiara nada de `ver_ingresos`. Sigue exigiendo que ningún permiso de entonces se pierda ni se gane.

- 3 dic 2026, fase 19. Lo ordenó el arquitecto; Máximo lo ve en el PR. Motivo común: Máximo decidió que en la 1.0.0 los mensajes los envía la persona desde el WhatsApp del negocio («copiar, pegar y enviar»), sin Central.
- Se retiran `avisos/` y `mensajes_producto/`: probaban el envío por Central (plantillas aprobadas, tope, horarios, estados entregado y leído), que ya no existe. Lo que protegían y sigue vigente (permiso, consentimiento, un aviso por cargo, máximo por semana, agrupaciones, no escribir por lo ya pagado, variables y escape) lo cubren `whatsapp/` y las pruebas portadas por el atacante después de construir (`whatsapp/test_portadas.py`, que no son selladas previas).
- `transferencias/test_transferencias.py`: `TAREAS_ANTES` ya no lleva `mensajes` ni `avisos` (la fase 19 las quita a propósito) y `test_8_…` abre `mensajes:panel` sin simular estados de Central.
- `whatsapp/test_whatsapp.py` (`test_a4_…`): la última comprobación buscaba `"><img`, que aparece en el encabezado normal del programa; ahora busca la carga hostil exacta `"><img src=x`. Las otras dos comprobaciones de escape no cambiaron.
- 3 dic 2026, fase 18b, vuelta 3 (sección 12-bis). Lo ordenó el arquitecto.
- `transferencias_vias/test_vias.py` (`test_v5_…_dias_despues`): con el mismo texto y fecha D+1 o D+3 la fila del estado de cuenta ya no se espera ligada: se espera detenida, con `parecido_a` = la raíz, y un solo pago. D+4 no cambia. Motivo: ligar en silencio con fecha distinta puede esconder un segundo pago real; solo se liga con certeza (rastreo igual, o misma fecha y mismo texto).
- En V1, V2, V4, V6, V8 y V9 la regla B exige además el motivo de `texto_parecido` en el movimiento; en V8 `parecido_a` es la raíz más antigua; en V4 la decisión de la persona va por la ruta `conciliacion:confirmar` con `es_otro_pago=si`. El importe de las pruebas pasa a $1,000.00 (el adeudo de un alumno nuevo) para que la carpeta no retenga por excedente.

- 3 dic 2026, fase 18b, vuelta 3 (sección 12-quater). Lo ordenó el arquitecto.
- `transferencias_vias/test_vias.py` (`test_v12_…[mismo]`): la fila del CSV con el mismo texto que el comprobante ya no se espera ligada: se espera detenida con `parecido_a` = la raíz y su motivo, sin pago. Motivo: un comprobante es una muestra suelta y no una lista completa; ligar por texto con un comprobante podía esconder un segundo pago real de la misma familia (demostrado en el ataque 2). Lo que se liga por rastreo (comprobante ↔ PDF) no cambia; V1 y V2 con el mismo texto siguen ligadas porque la fila coincide con el PDF del grupo (dos estados de cuenta), no con el comprobante.
- V5 suma el rastreo igual: se liga hasta 7 días sin depender de la ventana; a 8 queda posible duplicado (12-ter).

- 3 dic 2026, fase 18b, tras el ataque 3. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `transferencias_vias/test_vias.py` (`test_v15_…[csv]`): cuando el primer pago llegó por el estado de cuenta en CSV y el segundo llega por otro CSV con otra fecha, ya no se exige que quede detenido: se aplica solo, igual que antes de esta fase. Motivo: dos renglones de la MISMA vía con fechas distintas son transferencias distintas (el banco fecha cada movimiento una sola vez), y detenerlos metía revisiones sin comprobante de por medio (con CSV diarios se aplicaban 3 pagos de 7). El caso con comprobante no cambia: se detiene.
- 3 dic 2026, fase 18b, tras el ataque 4. Lo ordenó el arquitecto. El cambio anterior a `test_v15_…[csv]` SE DESHACE: la prueba vuelve a exigir que el segundo renglón quede detenido. Motivo: el ataque 4 mostró que el mismo estado de cuenta exportado otra vez con otra columna de fecha (operación contra fecha valor) daba dos pagos de la misma transferencia. Vale más una revisión a mano que un pago doble.

- 3 dic 2026, fase 20. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `facturas/test_facturas.py` (`test_b1_configurar_…`): el control final («con permiso y reingreso sí guarda») reenviaba el mismo formulario que ya se había mandado desde otra sesión, y el programa rechaza con razón un formulario repetido (ficha de envío). Ahora el control abre la pantalla y manda su propio formulario. Lo que la prueba exige (sin permiso o sin reingreso no se guarda) no cambió.

- 3 dic 2026, fase 22. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `pulido/test_dependencias.py` (`test_p7_los_formularios_que_nombra_el_contrato_…`): se quitaron de la lista `FormularioVenta` y `FormularioTransferencia`. Motivo: al leerlos, ningún campo suyo depende de otro (en la venta solo cambia el texto del botón; en el comprobante el banco y la fecha son opcionales siempre), y el contrato prohíbe declarar una dependencia que no existe.

- 3 dic 2026, fase 22, vuelta 2. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `pulido/test_billetes.py` (`_caso_reversion_de_pago`): el pago que luego se revierte ahora se cobra con billetes exactos (200 + 100 + 50) en vez de un billete de 500 con cambio. Motivo: Máximo decidió que toda salida de efectivo compruebe que la caja tiene esos billetes; el control «con las piezas correctas se registra» devolvía billetes que la caja nunca recibió. Lo que la prueba afirma no cambia.

- 4 dic 2026, fase 1.0.1, tras el ataque. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `cupo_equipos/test_cupo_equipos.py`: el caso «sin licencia activada se aprueba sin límite» se quitó de `test_4_sin_tope_se_aprueba_sin_limite` y se añadieron `test_4_sin_activar_solo_entra_la_primera…` y `test_4_licencia_sin_vigencia_solo_entra_la_primera`. Motivo: el ataque aprobó 6 computadoras antes de activar una licencia de 2 y se quedaron las 6; y con la licencia vencida el comando de consola aprobaba sin límite. Ahora, sin licencia vigente solo entra la primera computadora (la necesaria para activar o reactivar); las ya aprobadas se quedan.

## Fase 18b (transferencias)

Pruebas de ataque escritas contra `contrato-18b-transferencias.md` (sección 6, con los ajustes de la sección 7: solo recepción, sin `transferencias_whatsapp`), en `transferencias/test_transferencias.py`, una por ataque:

1. `test_1_…`: sin `registrar_transferencias`, `transferencias:lista` niega GET y POST; ni comprobante ni consulta.
2. `test_2_…`: misma clave con otras mayúsculas/espacios y dos envíos simultáneos: un solo pago; el otro `ya_registrado`.
3. `test_3_…`: `no_encontrado`, `no_coincide` u otra cuenta: sin pago ni movimiento.
4. `test_4_…`: se aplica el monto comprobado, no el tecleado.
5. `test_5_…`: matrícula en el concepto aplica a ese titular; referencia y concepto con matrículas distintas → `por_revisar` sin pago.
6. `test_6_…`: pago mayor que el adeudo: sin retener, sobrante a hermanos y resto como saldo a favor.
7. `test_7_…`: `pendiente` sigue el plan exacto (`agenda.vencidos(ahora)` con horas fijas), nunca más consultas que el plan, agotado → `por_revisar`; plan inválido → el de fábrica; `trabajador.TAREAS` sin cambios.
8. `test_8_…`: lista, configuración, ficha de pago y `mensajes:panel` sin «Banxico», «comisión», «cuesta» ni «costo».
9. `test_9_…`: paso `credito` del asistente (sin token → inicio; «No» y «Sí, con límite») y venta a cuenta rechazada sin crédito.
10. `test_10_…`: quitar un grupo con precios no borra tarifas sin `confirmar_borrado=1`.

`cep.consultar` siempre se sustituye (`cep_falso`) y `threading.Timer` también: ninguna prueba sale a Internet ni espera.

    python -m pytest -q selladas/transferencias

## Fase 19 (WhatsApp)

Pruebas de ataque de `contrato-19-whatsapp.md` (sección 8), escritas antes del código. Ninguna sale a Internet: `conftest.py` sustituye el cliente de Central por uno que falla si se llama y corta la red.

| Ataque | Prueba |
|---|---|
| A1 | `test_whatsapp.py::test_a1_…` (403 sin `enviar_whatsapp`; imagen negada sin sesión o con equipo no aprobado) |
| A2 | `test_a2_…` (sin consentimiento, con baja, sin teléfono o inválido: ni `Envio` ni enlace) |
| A3 | `test_a3_…` (`mensajes.enlace.crear` en modo `app` y `web`, y el enlace de la ventana) |
| A4 | `test_a4_…` (nombre, contacto y concepto con `<script>` y `"` salen escapados) |
| A5 | `test_a5_preparar_y_confirmar_…` y `test_a5_inexistente_…` |
| A6 | `test_a6_recordatorios_…` y `test_a6_maximo_por_semana_…` (`avisos.pendientes`, sin escrituras ni Central) |
| A7 | `test_a7_…` (`trabajador.TAREAS`) |
| A8 | `test_a8_archivos_…` y `test_a8_imagen_valida_…` (subida desde el formulario del panel) |
| A9 | `test_migracion.py` (de `mensajes` 0006 a la hoja nueva) |
| A10 | `test_a10_ninguna_pantalla_…` y `test_a10_la_imagen_del_recibo_…` |

El ataque E (escritorio, C#) no se sella aquí.

    python -m pytest -q selladas/whatsapp

## Fase 20 (facturas)

- `facturas/` sella los ataques B1–B10 de `contrato-20-facturas.md` (sección 6), escritos antes del código: hoy fallan por importación.
- Lo del programa de escritorio (sección 4) no se sella aquí.
- Los nombres de campos se leen del HTML del formulario; si no aparecen, se usan los del modelo del contrato (`rfc`, `nombre`, `codigo_postal`, `regimen`, `uso`, `correo`, `curp`, `nivel`, `folio_fiscal`, `accion`), `requiere_factura` (`si`/`no`), `revisado` y `facturas_programa`. En el alta, el nombre fiscal se busca como campo con «fiscal» y «nombre» (supuesto: `nombre_fiscal`).
- RFC y CURP son los ejemplos públicos de comprobación; ningún dato real. Ninguna prueba sale a Internet.

    python -m pytest -q selladas/facturas

## Fase 21 (licencia y autenticador)

Pruebas de ataque escritas contra `contrato-21-licencia-autenticador.md` antes de construir la fase, en `licencia_autenticador/`: `test_licencia.py` cubre C1–C4 (licencia como primer paso, código de activación, pantalla `licencias:estado`, valores de fábrica) y `test_autenticador.py` cubre C5–C10 (autenticador recordado en el equipo).
Ninguna sale a Internet: `licencias.cliente.enviar` se sustituye por un doble en todas (si una prueba lo olvida, falla). Las licencias se encienden con un `llaves.json` temporal y una llave de prueba generada al vuelo; los vencimientos se simulan moviendo fechas en la base.
Los nombres que el contrato no fija (cookie, casilla, rutas de «Olvidar equipos», etc.) están juntos al principio de `licencia_autenticador/ayudas.py`.

    python -m pytest -q selladas/licencia_autenticador

## Fase 22 (pulido)

Pruebas de ataque de `contrato-22-pulido.md` (P1–P10), escritas antes del código, en `pulido/`. Ninguna sale a Internet: `conftest.py` sustituye el cliente de Central y corta la red; nada espera.

| Ataque | Prueba |
|---|---|
| P1 | `test_billetes.py::test_p1_…` (6 plantillas, instalación de fábrica por el asistente) |
| P2 | `test_billetes.py::test_p2_…` (13 movimientos × 6 plantillas; cada caso lleva su control con piezas correctas) |
| P3 | `test_clics.py::test_p3_…` |
| P4 | `test_clics.py::test_p4_…` (filas de todas las tablas tras uno y dos POST por paso) |
| P5 | `test_clics.py::test_p5_…` (`mismo_envio`: las mismas cookies, como un doble clic; `tras_la_respuesta`) |
| P6 | `test_dependencias.py::test_p6_…` |
| P7 | `test_dependencias.py::test_p7_…` (recorre toda subclase de `ConDependencias`; el contexto de construcción va por nombre de parámetro) |
| P8 | `test_dependencias.py::test_p8_…` (asistente y recorrido de enlaces con sesión) |
| P9 | `test_envio_unico.py::test_p9_…` (estática sobre `sistema/estaticos/js/`) |
| P10 | `test_envio_unico.py::test_p10_…` |

Supuestos: en cierre y reconteo «sin piezas» es un envío sin ninguna casilla `d_` (unas casillas en cero son un conteo legítimo); «lo que el bloqueo necesita» es cargar `js/sistema.js` y tener botón de envío; el ayudante único vive en `sistema.js` y puede tener una sola llamada directa a `submit`. Los nombres están al principio de `pulido/ayudas.py`.

    python -m pytest -q selladas/pulido -p no:randomly
## Fase 18b, vuelta 3 (una transferencia, un solo registro)

Pruebas de ataque escritas contra las secciones 12, 12-bis, 12-ter y 12-quater del contrato antes de construir, en `transferencias_vias/test_vias.py`, una (o un grupo parametrizado) por caso:

- V1 y V2: comprobante → PDF → CSV y PDF → comprobante → CSV, con el CSV de texto igual (se liga al grupo) y distinto (queda por identificar con `parecido_a` = raíz): un solo pago.
- V3: CSV → PDF → comprobante tardío; si queda retenido se libera: un solo pago y el comprobante ligado al grupo.
- V4: `liberar` un retenido cuyo gemelo ya se aplicó, en los dos sentidos: no paga otra vez.
- V5: comprobante del día D y CSV de D+1 y D+3 (se detiene, aun con el mismo texto) y D+4 (se aplica); ventana de fábrica 3 y leída de `dias_tolerancia_transferencia`.
- V6: pendiente sugerido (retenido) o propuesto a un hermano y comprobante del otro: nada se aplica solo, ni al liberar.
- V7: familias distintas, mismo importe y día: los dos se aplican.
- V8: dos transferencias de la misma familia con rastreos distintos: las dos se aplican; las filas del CSV sin rastreo quedan para revisar.
- V9: ligar a mano contra un movimiento «no es cobro» se rechaza; contra una raíz con el pago cancelado o un grupo confirmado por el PDF se permite.
- V10: mismo rastreo con otro importe, en los dos sentidos: posible duplicado sin pago.
- V11: el mismo CSV en otra importación (con columna de descripción, carpeta contra manual y al revés): no hay segundo pago.
- V12: raíz con el pago cancelado (conserva la sugerencia) y luego el CSV (mismo texto o distinto): detenido, no se aplica solo.
- V13: misma cuenta del pagador que el CSV atribuiría a otra familia (por matrícula o por regla de pagador): no se aplica solo.
- V14: aplicar a mano con parecido: sin `es_otro_pago=si` (ni desde la cola) no se aplica; con él sí.
- V15: segundo pago real dos días después con el mismo texto: queda detenido y, con «es otro pago», la familia tiene dos pagos.
- V16: comprobante con la matrícula de otra familia, corregido a mano, y luego el CSV: detenido, un pago.
- V17: dos transferencias iguales de la misma familia el mismo día (CSV primero o comprobante primero): nada se liga en silencio; tras decidir, dos pagos.
- V18: 30 familias, 10 con comprobante y CSV con las 30: 20 aplicadas solas, 10 detenidas hacia su propio grupo, ningún aviso hacia otra familia; tras «Es el mismo movimiento», 30 pagos.
- V19: raíz «no es cobro»: el PDF con su rastreo se liga sin pago; el CSV con su matrícula se detiene; un comprobante con su clave queda por revisar.
- V20: alumno que cambia de familia entre vías: un solo pago.

`cep.consultar` y los temporizadores se sustituyen; las ayudas están en `transferencias_vias/ayudas.py`.

    python -m pytest -q selladas/transferencias_vias -p no:randomly
## Fase 1.0.1 (Central limita cuántas computadoras usa cada negocio)

Pruebas de ataque escritas contra la sección 4 del contrato 1.0.1 antes de construir. Programa en `cupo_equipos/test_cupo_equipos.py` (53 pruebas: ataques 1 a 8 y 10); Central en `central/test_cupo_equipos.py` (26 pruebas: ataque 9). Las ayudas están en `cupo_equipos/ayudas.py` y reutilizan `licencia_autenticador` (llaves de prueba, licencia firmada) y `pruebas.conftest` (cada cliente de prueba trae su computadora aprobada, que cuenta para el tope).

- Controles que pasan desde antes: sin tope en `libre`, `por_activar` y licencia sin `equipos:N`; `CAMPOS["licencia"]` y `FORMATO` sin cambio; una licencia con `equipos:3` pasa `licencia.abrir`; solo `aprobar_dispositivo` pone `APROBADO` (búsqueda AST en `sistema/`).
- El ataque 7 usa dos hilos reales con barrera contra la base SQLite de pruebas (`transaction=True`).
- Ninguna solicitud del producto aprueba computadoras hoy: el camino «solicitud» lo cubre la búsqueda AST.

    python -m pytest -q selladas/cupo_equipos -p no:randomly
    python -m pytest -q --ds=proyecto_central.ajustes_pruebas selladas/central -p no:randomly
## Fase 1.0.2 (correcciones de la primera prueba de usuario)

Pruebas de ataque escritas contra la sección 8 del contrato 1.0.2 antes de construir, en `prueba_de_usuario/` (86 pruebas, ataques 1 a 9; el 10 es correr las selladas anteriores). Ayudas y textos exactos en `prueba_de_usuario/ayudas.py`; reutilizan `pruebas.conftest`, `pruebas.libro_ayudas`, `cupo_equipos`, `licencia_autenticador`, `pulido` y `facturas`.

- A1 y A2: cargo manual y tarifa nueva; las comas de miles válidas y todo lo que va sin coma son controles que ya pasan.
- A3 y A4: se recorren Equipos → Aprobar → «Confirma tu contraseña»; la «página desde la que se envió» llega en el Referer del navegador (el producto puede llevarla además en un campo oculto o la sesión). Externas por Referer, por campo oculto alterado y por `siguiente` (control).
- A5: la carpeta de la instancia es temporal (`COBRO_INSTANCIA`), el archivo lo crea `inicializar` y el token se cambia con `inicializar --nuevo-token` (lo que corre `token-nuevo.ps1`), sin recargar ajustes.
- A6: cobro de $350 con $500 y cambio rechazado (falta, sobra, otras piezas), en página completa y en panel.
- A7: `licencias.servicios.renovar` se sustituye por un doble; sin activar se espera «Primero activa…» aunque Central contestara un rechazo.
- A8: lectura de `CurUninstallStepChanged` en `instalacion/ariasmos.iss`.
- A9: factura de inscripción en efectivo, familia «Familia …» en Cobrar y saludo por hora (zona del negocio America/Tijuana).

    python -m pytest -q selladas/prueba_de_usuario -p no:randomly
## Fase 1.2.0 · 1 (nombre visible «Aries»)

Pruebas de ataque escritas contra la «Lista cerrada de ataques» del contrato 1.2.0 (nombre) antes de construir, en `nombre/` (15 pruebas). Ayudas en `nombre/ayudas.py`; reutilizan `pruebas.conftest`, `pruebas.libro_ayudas`, `pruebas.actualizaciones_ayudas` y `licencia_autenticador`.

- `test_identificadores.py` (ataques 1 a 7): licencia y aviso de actualización firmados con `ariasmos`, sobre con la marca vieja armado byte a byte, archivo de conexión (Python, patrón de `conexion.ps1` y constantes de C#), respaldo `ariasmos-….respaldo`, cookie `ariasmos_recordado` y cabeceras `X-Ariasmos-*`, e identificadores de `ariasmos.iss`, servicios y `.ps1` comparados con valores copiados de `origin/main` (c1b823e). Pasan desde antes.
- `test_nombre_visible.py` (ataques 8 a 10): entrada, inicio con el aviso «Lista para instalar», recibo, ficha de pago, asistente y licencia vencida (pantalla y texto del bloqueo). «Texto visible» es lo que queda sin etiquetas, atributos, `<script>`, `<style>` ni comentarios. El ataque 9 cambia `nucleo.marca.NOMBRE` con `monkeypatch` (el nombre debe leerse al rendir) y revisa también el PDF del recibo, `Marca.cs`, el `#define NombreVisible` y que ninguna plantilla, `.py` de `sistema/` ni `.js` escriba el nombre a mano. Hoy fallan: `nucleo.marca` no existe.

Ninguna sale a Internet.

    python -m pytest -q selladas/nombre -p no:randomly
## Fase 1.2.0 Mac (lanzador del modo completo)

Pruebas de ataque escritas contra `contrato-1.2.0-mac.md` (secciones 5.3, 7.3 y 10) antes del código, en `mac/`. Solo lo que corre en Linux sin macOS: el lanzador `mac/Recursos/lanzador_mac.py` y los archivos de dependencias. Hoy fallan porque esos archivos no existen.

- `test_lanzador.py`: ataque 5 (sin cookie o equivocada, otro `Host`, cabeceras `X-Forwarded-*`/`Forwarded`, secreto inválido → salida 2, el secreto no sale en argumentos, entorno, disco, salida ni respuestas) y ataque 10 del lanzador (dos lanzadores sobre los mismos datos no cruzan su secreto; servidor y trabajador mueren al cerrarse su entrada, también si la app muere de golpe; carpetas 0700 y archivos 0600 con umask 022 en el padre).
- `test_dependencias.py`: ataque 8 estático (`dependencias.json` y `requisitos-mac.txt` con versión y un solo SHA-256 por pieza, iguales a la tabla 7.3 y a `requisitos-windows.txt`).
- Supuesto: el lanzador busca `app/` en la carpeta padre de la suya (`Contents/Resources/lanzador/` → `Contents/Resources/app/`); las pruebas arman esa forma en una carpeta temporal con enlaces al código. La instancia la crean `manage inicializar --sin-https` y `manage migrate` por el propio lanzador.
- Fuera (necesitan macOS): ataques 1–4, 6, 7, 9, la construcción del ataque 8 y el candado `aries.lock` del 10.

    python -m pytest -q selladas/mac -p no:randomly

## Fase 1.2.0 · turno justo, zona Central

Pruebas de ataque escritas antes del código contra `contrato-turno.md` con lo que manda el matemático (`DISENO-turno.md` §0 C1–C6 y §4), en `turno_central/` (5 pruebas). Central real (Django) servida por waitress en hilos; plazos cortos por `Ajuste` (`turno_plazo`, `turno_espera`, `turnos_maximo`, `turnos_por_equipo`). Las carreras se repiten dentro de cada prueba (6 traspasos y 5 vencimientos) con cuatro hilos que anexan sin turno sin parar.

- `test_1_…` (ataque 1): no admitida, de otro negocio o revocada: 403 al pedir y al soltar, sin quedar en la fila; un equipo de otro enlace no suelta el turno ajeno.
- `test_2_…` (ataques 2, 9 y 11): sin token, token inventado, vencido o de otro enlace → `en_turno` con la cabeza; reenvío guardado → `ya_estaba`; base vieja → `base_vieja`; nadie entra sin turno justo después de que el dueño anexa.
- `test_3_…` (ataques 3, 13 y 14): a partir de la tercera ficha del mismo equipo y con el cupo global lleno → 200 `{"estado":"ocupado"}` al instante; hilos libres; sin rechazos anotados y avisos sin 429; quien llegó primero recibe el turno primero.
- `test_4_…` (ataque 4): el dueño nunca anexa: el turno pasa al vencer el plazo, nadie se cuela en ese instante y el token vencido recibe `en_turno`.
- `test_7_…` (ataque 7): quitar al dueño pasa el turno al instante; quitar a quien espera le contesta 403 y no retrasa a nadie.

Hoy fallan: `/v1/enlace/turno` responde 404.

    python -m pytest -q --ds=proyecto_central.ajustes_pruebas selladas/turno_central -p no:randomly

## Turno justo, zona programa (1.2.0)

Pruebas de ataque escritas antes del código contra `contrato-turno.md` con lo que manda el matemático (`DISENO-turno.md` §0 C1–C9, §4 y §5), en `turno_programa/` (5 pruebas). Computadoras del programa en procesos (`nodo_turno.py`, que reutiliza `pruebas/enlace/nodo.py`) contra la Central real con waitress (`pruebas/enlace/central_real.py`). Las fallas de red se cuelgan de `licencias.servicios._pedir_firmado` y `licencias.cliente.enviar`; las órdenes de protocolo crudo usan la misma firma del programa.

- `test_seis_escritores_…` (ataque 8): seis computadoras, una 0.4 s más lenta por escritura, carga sostenida; nadie termina en error, cada operación se ejecuta 2 veces como mucho, cobros sin repetir ni perder, bases iguales fila por fila y una sola cadena en Central. Para seis computadoras sube `equipos_maximo` y el tope del negocio antes de activar (de fábrica son 4).
- `test_dos_escritores_…` (ataques 5, 9 y 11): misma base con y sin turno, en carrera con semilla; `ya_estaba` antes que `en_turno`; con `base_vieja` el turno sigue.
- `test_corte_tras_aceptar_…` (ataque 6): Central acepta la entrada con turno y la respuesta se pierde; se reenvían los mismos bytes y queda una entrada.
- `test_respuesta_incierta_…` (ataque 10, caso C4): la petición original se demora, el reenvío ve `en_turno`; el programa nunca dice «no se guardó» y el cobro entra una vez.
- `test_ventana_y_trabajador_…` (ataque 12, C2): dos procesos de la misma computadora en la fila a la vez, ninguno echa al otro; después, carga con otra computadora.

Hoy fallan: `POST /v1/enlace/turno` responde 404, el programa no pide turno, o `SinTurno`. Las carreras usan semilla fija (fija importes, retrasos y órdenes, no el orden exacto de los hilos). Unos 3 minutos.

    python -m pytest -q selladas/turno_programa -p no:randomly

**Corrección del arquitecto (18 dic 2026):** en `turno_programa/ayudas.py`, `en_hilo` no aceptaba argumentos con nombre y dos pruebas lo llaman así (`ficha=`, `entrada=`, `turno=`); fallaban con `TypeError` antes de probar nada. Se añadió `**nombrados`. No se cambió ninguna afirmación de las pruebas.
