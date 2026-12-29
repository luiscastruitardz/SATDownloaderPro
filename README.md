# Descarga XML SAT

Antes «SATDownloaderPro»: las carpetas de datos, el programa y este repositorio conservan ese nombre.

Sistema profesional para descarga masiva de CFDI desde el SAT.

## Instalar

```powershell
python -m pip install -r requirements.txt
```

## Abrir la aplicación

```powershell
pythonw app.py
```

Secciones:

- **Panel**: XML del mes, solicitudes en proceso, descarga automática, vigencia de la e.firma
  y mapa de cobertura de los últimos 12 meses (clic en un mes abre su carpeta).
- **Descargar**: periodo rápido (ayer, últimos 7 días, este mes, mes anterior) o personalizado,
  Recibidos/Emitidos, XML o Metadata. Los periodos largos se parten por mes. Avisa antes de
  usar la segunda y última oportunidad que da el SAT con los mismos datos. La app verifica
  y descarga sola cada pocos minutos.
- **XML Descargados**: recibidos y emitidos por mes, con buscador y filtros. Cada recibido se valida al
  descargarse: «OK», o qué está mal, con su fundamento y qué pedir. Reglas en `docs/validacion-xml.md`.
- **Reportes**: Excel de complementos de pago y de retenciones (PUE por emisión, PPD por pago),
  con el resumen mensual en pantalla.
  También avisa de posibles facturas duplicadas entre proveedores (`docs/facturas-duplicadas.md`).
- **DIOT**: validar lo pagado en el mes, comparativa contra el visor y archivo de la carga batch.
- **IVA**: «Previo de IVA» estima cuánto se pagaría a una fecha con lo que ya está en el banco. «Validar IVA»
  compara por mes y año lo declarado, o lo que se va a declarar, contra los auxiliares de contabilidad,
  los XML y la DIOT.
- **Impuestos**: cédula para llenar la declaración de IVA, retenciones de IVA e ISR e ISR por sueldos,
  por fecha de pago, comparada con el visor de nóminas y los auxiliares de Microsip. Ya presentada,
  se carga el PDF de la declaración y se compara con los XML. Criterios en `docs/impuestos.md`.
- **Descarga automática**: hora (de lunes a sábado), qué bajar, estado de la tarea de Windows y bitácora.
- **Empresas y e.firma**: e.firmas guardadas (contraseña cifrada con el usuario de Windows).
- **Configuración**: carpeta de XML.

La app es para un usuario de Windows en una computadora; maneja varias empresas.

## Línea de comandos

`python scripts/descarga.py --help` hace lo mismo sin ventana (lo usa la descarga automática).
