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
