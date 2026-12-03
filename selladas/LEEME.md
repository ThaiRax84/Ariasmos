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
