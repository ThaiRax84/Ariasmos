# Guía de instalación de Aries en Mac

Esta guía es para la persona que instala Aries (logariasmoús), antes Ariasmos, en una Mac. No hace falta saber programar.

## Lo que necesitas

- Una Mac con **chip Apple** (M1 o más nuevo) y **macOS 13 o más nuevo**.
- Una cuenta de GitHub con acceso al proyecto, para descargar el programa.
- Recomendado: **FileVault** activado (Ajustes del Sistema › Privacidad y seguridad › FileVault). Así los datos del negocio quedan cifrados si se pierde o se roba la Mac.

## Dos formas de usar Aries en una Mac

- **Conectarme a la computadora principal del negocio**: la Mac solo muestra el programa; los datos están en la computadora principal con Windows. Es lo que se usa si el negocio ya tiene una.
- **Llevar aquí el programa completo**: la Mac guarda los datos del negocio y solo se usa desde esa Mac. No atiende a otras computadoras.

No uses una Mac en modo completo y una computadora con Windows a la vez para el mismo negocio: serían dos bases de datos distintas. Los datos pertenecen a la cuenta de macOS que instaló Aries.

## Instalar

1. En GitHub abre la pestaña **Actions**, elige **Aries para Mac** y entra a la ejecución más reciente que esté en verde.
2. En **Artifacts** descarga `aries-mac`. Hay que haber entrado con la cuenta de GitHub.
3. Abre el `.zip` y luego el archivo `.dmg`. Arrastra **Aries** a **Aplicaciones**.
4. Abre **Terminal** (Launchpad → Otros → Terminal), pega esta orden y presiona Enter:

   ```
   xattr -dr com.apple.quarantine /Applications/Aries.app
   ```

   Es la única orden de Terminal que hace falta. Quita el aviso de macOS por programa descargado de internet.
5. Abre **Aries** desde Aplicaciones. Si macOS aún lo bloquea, ve a Ajustes del Sistema › Privacidad y seguridad y elige **Abrir de todas formas**.
6. La primera vez elige cómo vas a usar esta Mac:
   - **Conectarme a la computadora principal**: elige el archivo de conexión que se genera en la computadora principal, en **Equipos** › **Conectar otra computadora**. Después, en esa computadora principal, aprueba esta Mac en **Equipos**.
   - **Llevar aquí el programa completo**: Aries muestra un **token**. Anótalo: se pide una sola vez en el primer paso del asistente. Si lo pierdes, usa el menú Aries › **Token nuevo del asistente…**. Luego sigue el asistente.
7. macOS puede pedir permiso para usar la red local (modo conectado) o para entrar a carpetas, por ejemplo la de respaldos. Acepta.

## Actualizar

Si el programa avisa que hay una versión nueva, en Mac no se instala desde el aviso. Se hace así:

1. Cierra Aries.
2. Descarga el `.dmg` nuevo como en **Instalar** y arrastra Aries a Aplicaciones; elige **Reemplazar**.
3. Pega otra vez la orden de Terminal del paso 4 y abre Aries.

En modo completo, Aries guarda sola una copia de los datos y actualiza la base antes de abrir. Puede que macOS vuelva a pedir los permisos de carpetas.

## Cambiar cómo se usa la Mac

En el menú Aries elige **Cambiar cómo se usa esta Mac…**. No borra datos. Aries se cierra y al abrirlo de nuevo vuelve a preguntar.

## Desinstalar

1. Arrastra Aries de Aplicaciones a la Papelera.
2. Los datos se quedan guardados. Para quitarlos, **después de hacer un respaldo**: en Finder elige Ir › **Ir a la carpeta…**, escribe `~/Library/Application Support` y arrastra la carpeta **Aries** a la Papelera. Quedan ahí hasta que la vacíes.
