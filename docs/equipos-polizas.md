# SAT Downloader Pro en los equipos de pólizas

Quienes emiten pólizas bajan del portal del SAT los XML **recibidos de hoy** (o de
los días que necesiten) a la carpeta compartida de GERENCIACIGSA, y después los
cargan en la app de pólizas (https://serverm/) con **«Importar de la carpeta de
descarga y actualizar»**.

## Qué ven en esos equipos

- Menú: **Panel**, **Descarga masiva** (solo XML recibidos) y **Reportes**.
- Sin WebService, sin e.firma, sin descarga automática y sin Configuración.
- Los XML se guardan en `\\GERENCIACIGSA\Recibidos\<RFC>\<AAAA-MM>\<uuid>.xml`, la
  misma carpeta que ya importa la app de pólizas.
- La contraseña CIEC la captura el administrador una vez por empresa; queda cifrada
  con el usuario de Windows de esa persona y la pantalla solo dice «Contraseña CIEC
  guardada en esta computadora». Ellos solo escriben el captcha.

## Armar el instalador (en el equipo del administrador)

    python -m pip install pyinstaller
    python scripts/crear_instalador.py

Deja `dist\Instalar SATDownloaderPro.exe`. Lleva las empresas guardadas en este
equipo (solo RFC y nombre; nunca e.firma ni CIEC) y la carpeta `\\GERENCIACIGSA`
(otra con `--carpeta`).

## Instalar en cada equipo

1. Con la sesión de Windows de la persona, ejecutar `Instalar SATDownloaderPro.exe`
   (no pide permisos de administrador). Se instala en
   `%LOCALAPPDATA%\Programs\SATDownloaderPro` con acceso directo en el escritorio.
2. Abrir **Descarga masiva**, elegir cada empresa, escribir la CIEC, el captcha y
   **Entrar**. Al entrar, la CIEC queda guardada.
3. Para actualizar la app, volver a ejecutar un instalador nuevo: se conserva la
   CIEC (los datos viven en `%LOCALAPPDATA%\SATDownloaderPro`).

## Requisitos

- GERENCIACIGSA encendido y con las carpetas `Recibidos` y `Emitidos` compartidas.
- Los reportes que usan metadata (XML faltantes, «Metadata vs XML» del Panel) solo
  funcionan si también se comparten `RecibidosMetadata` y `EmitidosMetadata`.
