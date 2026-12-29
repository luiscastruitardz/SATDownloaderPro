# Descarga XML SAT en los equipos de pólizas

Quienes emiten pólizas bajan del portal del SAT los XML **recibidos de hoy** (o de
los días que necesiten) a la carpeta compartida de GERENCIACIGSA, y después los
cargan en la app de pólizas (https://serverm/) con **«Importar de la carpeta de
descarga y actualizar»**.

## Qué ven en esos equipos

- Menú: **Panel**, **Descarga masiva** (solo XML recibidos), **XML Descargados**, **Reportes**, **DIOT**, **IVA** e **Impuestos**.
- En Reportes no salen Nóminas, XML faltantes ni Metadata a Excel, y en XML Descargados no salen los recibos de
  nómina. Esto los oculta en la app; el acceso a la carpeta `Emitidos` se controla en Windows.
- Consultan la misma información que el administrador (ver «Compartir la información») y no la modifican: no pueden
  marcar ni aplicar en la DIOT, generar su archivo, cargar declaraciones ni autorizar XML. Sus Excel se guardan en
  los Documentos de su computadora.
- Sin WebService, sin e.firma, sin descarga automática y sin Configuración.
- Los XML se guardan en `\\GERENCIACIGSA\Recibidos\<RFC>\<AAAA-MM>\<uuid>.xml`, la
  misma carpeta que ya importa la app de pólizas.
- La contraseña CIEC la captura el administrador una vez por empresa; queda cifrada
  con el usuario de Windows de esa persona y la pantalla solo dice «Contraseña CIEC
  guardada en esta computadora». Ellos solo escriben el captcha.

## Armar el instalador (en el equipo del administrador)

    python -m pip install pyinstaller
    python scripts/crear_instalador.py

Deja `dist\Instalar Descarga XML SAT.exe`. Lleva las empresas guardadas en este
equipo (solo RFC y nombre; nunca e.firma ni CIEC) y la carpeta `\\GERENCIACIGSA`
(otra con `--carpeta`).

## Instalar en cada equipo

1. Con la sesión de Windows de la persona, ejecutar `Instalar Descarga XML SAT.exe`
   (no pide permisos de administrador). Se instala en
   `%LOCALAPPDATA%\Programs\SATDownloaderPro` con acceso directo en el escritorio.
2. Abrir **Descarga masiva**, elegir cada empresa, escribir la CIEC, el captcha y
   **Entrar**. Al entrar, la CIEC queda guardada.
3. Para actualizar la app, volver a ejecutar un instalador nuevo: se conserva la
   CIEC (los datos viven en `%LOCALAPPDATA%\SATDownloaderPro`).

## Compartir la información

1. En la app del administrador: **Configuración → Consulta de los equipos de pólizas → Activar**. Se crea la
   carpeta `Consulta` dentro de la carpeta de XML y ahí se copian el Excel de Bancos, lo aplicado en la DIOT, las
   declaraciones cargadas, lo autorizado y la metadata. En los recibos de nómina se quitan el empleado y el importe.
2. Compartirla en Windows **solo de lectura** y solo para la cuenta de los equipos de pólizas (PowerShell como
   administrador):

       New-SmbShare -Name Consulta -Path 'C:\elcfdi\DescargaMasiva\Consulta' -ReadAccess 'polizasxml'

La copia se actualiza cada minuto con la app del administrador abierta, y al terminar la descarga automática. Para
ver lo nuevo, en pólizas se vuelve a cargar o calcular. No se comparten los auxiliares ni el visor de nóminas de
Impuestos. Para dejar de compartir: quitar el recurso `Consulta` en Windows y borrar la carpeta.

## Solo recibidos en la carpeta Recibidos

En esos equipos los XML se bajan únicamente con **Descarga masiva**; no se guarda ni se copia nada a mano en
`Recibidos`. Si pasa, la app del administrador lo corrige cada vez que valida: mueve a `Apartados` los emitidos que ya
están en `Emitidos` y las copias dentro del mismo mes, avisa cuántos fueron y qué cuenta los guardó, y deja la relación
en Excel. No borra nada, y lo que no tiene original no se mueve.

## Requisitos

- GERENCIACIGSA encendido y con las carpetas `Recibidos` y `Emitidos` compartidas.
- No hace falta compartir `RecibidosMetadata` ni `EmitidosMetadata`: la segunda trae los sueldos. Los equipos de
  pólizas usan la copia de `Consulta`.
