# Sección «Impuestos»

Ayuda a llenar la declaración mensual y después valida lo presentado contra los XML.
La app solo calcula y compara: no presenta ni modifica declaraciones.

## Qué incluye

IVA, IVA retenido, ISR retenido (servicios profesionales, arrendamiento y RESICO) e ISR
retenido por sueldos y salarios. No incluye el ISR propio de la empresa ni el impuesto sobre nómina.

## Criterios (decididos por el contador)

| Concepto | En qué mes entra |
|---|---|
| IVA cobrado, facturas PUE emitidas | Fecha de la factura |
| IVA cobrado, complementos emitidos | Fecha de **pago** del complemento, aunque se timbre después |
| IVA acreditable | Lo validado en la DIOT del mes (fecha de pago) |
| Retenciones de IVA e ISR | Fecha de pago; si se pagó antes de la factura, el mes de la factura |
| ISR por sueldos | Fecha de pago del recibo de nómina |

- Los cancelados se quitan con la metadata del SAT.
- RESICO es la retención de ISR menor al 5% de la base; el resto es arrendamiento o servicios profesionales.
- Las notas de crédito emitidas se informan, pero no se restan solas: lo decide el contador.

## De dónde salen los datos

- XML y metadata ya descargados, y las decisiones aplicadas en «DIOT».
- Visor de nóminas del SAT (`DetalleMensual.RFC..AAAA.xlsx`).
- Auxiliares de Microsip (Mayores y auxiliares). Las cuentas se reconocen por su **nombre**,
  para que sirva en las dos empresas; las «PTE PAGO» no se toman.
- Declaración presentada en PDF: la del formato nuevo y la de una hoja (R14, ISR retenido).

## Caminos considerados

1. **Dentro de la app, usando lo validado en la DIOT** (elegido): IVA, DIOT y retenciones salen del mismo papel de trabajo.
2. Seguir con `impuestos_mensual.py`: ya funciona, pero depende de otro Excel y solo sirve para Cigsa Laguna.
3. Pedir los datos del prellenado al SAT: requiere entrar a su portal y no explica diferencias por factura.

## Archivos

- `reports/tax_return.py`: lee la declaración en PDF.
- `reports/tax_sources.py`: lee el visor de nóminas y los auxiliares.
- `reports/taxes.py`: cédula, comparativa y Excel.
- `ui/pages/taxes.py`: pantalla.
- Lo cargado se guarda en `Documentos\SATDownloaderPro\Impuestos\RFC\AAAA-MM`.
