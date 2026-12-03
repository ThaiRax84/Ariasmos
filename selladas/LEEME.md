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

- 3 dic 2026, fase 20. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `facturas/test_facturas.py` (`test_b1_configurar_…`): el control final («con permiso y reingreso sí guarda») reenviaba el mismo formulario que ya se había mandado desde otra sesión, y el programa rechaza con razón un formulario repetido (ficha de envío). Ahora el control abre la pantalla y manda su propio formulario. Lo que la prueba exige (sin permiso o sin reingreso no se guarda) no cambió.

- 3 dic 2026, fase 22. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `pulido/test_dependencias.py` (`test_p7_los_formularios_que_nombra_el_contrato_…`): se quitaron de la lista `FormularioVenta` y `FormularioTransferencia`. Motivo: al leerlos, ningún campo suyo depende de otro (en la venta solo cambia el texto del botón; en el comprobante el banco y la fecha son opcionales siempre), y el contrato prohíbe declarar una dependencia que no existe.

- 3 dic 2026, fase 22, vuelta 2. Lo ordenó el arquitecto; Máximo lo ve en el PR.
- `pulido/test_billetes.py` (`_caso_reversion_de_pago`): el pago que luego se revierte ahora se cobra con billetes exactos (200 + 100 + 50) en vez de un billete de 500 con cambio. Motivo: Máximo decidió que toda salida de efectivo compruebe que la caja tiene esos billetes; el control «con las piezas correctas se registra» devolvía billetes que la caja nunca recibió. Lo que la prueba afirma no cambia.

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
