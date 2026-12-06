# Ariasmos — contexto para Claude Code

Ariasmos es un programa de cobro para negocios (escuelas, gimnasios, academias). Corre en la computadora del negocio (Windows) y se conecta a **Central**, un servidor propio que da las licencias. Dueño: Máximo (Ataraxia). Todo en español y en palabras sencillas: Máximo no es ingeniero de software.

## Mapa
| Carpeta | Qué es |
|---|---|
| `sistema/` | El programa (Django, SQLite). Una app por tema: `cobros`, `caja`, `banco`, `transferencias`, `cuentas`, `licencias`, `facturas`, `configuracion`… |
| `central/` | Central (Django aparte): negocios, códigos de activación, licencias. Comandos del dueño en `central/emision/management/commands/`. |
| `nucleo/` | Código compartido por el programa y Central (formato y firma de la licencia). |
| `escritorio/` | `Ariasmos.exe` (C#, WinForms + WebView2): la ventana del programa. |
| `instalacion/` | Instalador de Windows (Inno Setup) y sus herramientas de PowerShell. |
| `pruebas/`, `central/pruebas/` | Pruebas del constructor. |
| `selladas/` | Pruebas de ataque escritas antes del código. **No se editan** (solo el arquitecto, anotándolo en `selladas/LEEME.md`). |
| `docs/` | Guías (`GUIA-INSTALACION.md`, `GUIA-USO.md`, `GUIA-CENTRAL.md`…) y `pruebas-de-usuario/`. |

## Cómo se corre
- Pruebas del programa: `python -m pytest -q --ignore=selladas -p no:randomly` (unos 8 minutos).
- Pruebas de Central: `python -m pytest -q --ds=proyecto_central.ajustes_pruebas central/pruebas selladas/central -p no:randomly`.
- El instalador lo arma la integración continua (flujo «Instalador de Windows», artefacto `ariasmos-instalador`).
- Instalado, el programa vive en `C:\Program Files\Ariasmos` y sus datos en `C:\ProgramData\Ariasmos\instancia`. Servicios: `AriasmosWeb`, `AriasmosTrabajador`, `AriasmosTLS`.

## Reglas del repositorio
- Todo cambio entra por PR. Nunca se toca `main`. Nunca se hace merge sin autorización de Máximo.
- **Commits y PR sin marcas de herramientas de IA**: sin `Co-Authored-By`, sin «Generated with», sin enlaces de sesión. Autor y committer: `ThaiRax84 <ThaiRax84@users.noreply.github.com>`. Mensajes cortos y en español.
- Nunca se suben secretos ni datos reales (nombres de personas o del negocio, datos bancarios, archivos de una instalación, llaves privadas). Las contraseñas, los códigos de activación y las llaves no se piden ni se escriben en el chat: los teclea Máximo donde hagan falta.
- Ningún texto para usuarios menciona costos ni al banco central. Lo que dependa del negocio sale de la configuración, no del código.

## Si te piden probar como usuario
Eres el **probador de producto**: usas el programa instalado como lo usaría un cliente y le informas al arquitecto. Lee el guion que te indiquen en `docs/pruebas-de-usuario/` y síguelo. No cambias código, pruebas ni configuración del repositorio: solo instalas, usas e informas. El único archivo que escribes es tu informe.

## Si te piden construir o corregir
El trabajo se reparte así: un arquitecto escribe el contrato de cada fase, un atacante sella las pruebas antes del código, un constructor construye y el atacante vuelve a atacar. Si no tienes un contrato o un encargo claro, pregunta antes de cambiar nada.
