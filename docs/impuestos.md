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

## Validar IVA (en «IVA»)

Por mes y año, compara tres fuentes: lo declarado, los auxiliares de contabilidad y los XML con lo
validado en la DIOT. Renglones: IVA trasladado, IVA acreditable, neto, IVA retenido, ISR 10% e ISR 1.25%.

- **Declaración presentada**: toma los importes del PDF, normal o complementaria. **Antes de presentar**:
  se escriben los importes; quedan guardados por mes.
- Los auxiliares son las hojas «IVA Acre», «IVA Tras» y «Ret» de
  `Documentos\EMPRESAS\<empresa>\BANCOS\BANCOS <año> <empresa>.xlsx`. La app lo toma de ahí, sin elegirlo;
  también de ahí sale el control de pagos de la DIOT. Lee lo último **guardado** en Excel.
- La póliza de cierre del mes («Cancelacion de Iva») no es movimiento: se usa para avisar si algo cambió
  después del cierre. En retenciones, los cargos son pagos al SAT y no cuentan.
- «Falta validar» quiere decir que hay facturas del mes sin decidir en la DIOT. Diferencias hasta $1 cuadran.
- «Cuadra en suma»: el ISR 10% y el RESICO se declararon en un solo renglón.

## Previo de IVA (en «IVA»)

Cuánto se pagaría si el mes cerrara en la fecha elegida. Contabilidad va atrás del banco, así que se suma:

| Concepto | De dónde sale |
|---|---|
| Cobrado y acreditable con póliza | Hojas «IVA Tras» e «IVA Acre», hasta la fecha |
| Cobros sin póliza | Complementos y facturas PUE sin póliza, y depósitos por el importe exacto de una factura |
| Público en general (estimado) | Depósitos sin póliza de hasta $20,000, con el 16% incluido, mientras no exista la factura global |
| Pagos sin póliza | Pagos del banco cruzados con su factura |
| Comisiones | El IVA que cobró el banco |

- Una póliza con fecha posterior al corte no cuenta como registrada: sirve también para ver un mes ya cerrado.
- **Cruce de pagos**: el proveedor se reconoce por su RFC, por su cuenta (según lo ya pagado) o por su nombre, y el
  importe debe coincidir: una factura, varias facturas o varios pagos de una factura. Si hay duda queda «Por confirmar» y no se suma.
- «Ya tiene póliza…, pero su factura sigue sin pago»: el pago se registró sin IVA, casi siempre con otro folio. Tampoco se suma.
- «Por cobrar» y «Por pagar»: lo marcado muestra cómo quedaría el cierre; se guarda por mes.
- **Visor**: si la hoja «Visor I» trae el mes, compara el IVA cobrado (emitidos) y el acreditable (recibidos) y lista
  cada diferencia. El visor suma las PUE aunque no estén pagadas (menos las recibidas en efectivo); el previo, solo lo pagado.
- Es un estimado antes de saldos a favor. No modifica el Excel ni la DIOT.

## Retención de ISR 1.25% a proveedores RESICO

Toda factura vigente de una persona física (RFC de 13) con régimen 626 debe traer la retención de ISR del
1.25% sobre el importe sin IVA (artículo 113-J de la LISR; incluye venta de bienes, servicios y renta).
Se ve en «Validar IVA», pestaña «RESICO por revisar» (facturas del mes en la DIOT), y en «Reportes», por periodo.

- **Sin retención**, **Retención distinta** (más de $1 de diferencia) y **Otro régimen** (el mismo proveedor
  factura con 626 y con otro régimen en el año).
- **Exenta con leyenda**: sector primario; solo si la descripción cita el artículo 113-E, noveno párrafo.
  Sin la leyenda se marca como «Sin retención».

## Caminos considerados

1. **Dentro de la app, usando lo validado en la DIOT** (elegido): IVA, DIOT y retenciones salen del mismo papel de trabajo.
2. Seguir con `impuestos_mensual.py`: ya funciona, pero depende de otro Excel y solo sirve para Cigsa Laguna.
3. Pedir los datos del prellenado al SAT: requiere entrar a su portal y no explica diferencias por factura.

## Archivos

- `reports/tax_return.py`: lee la declaración en PDF.
- `reports/tax_sources.py`: lee el visor de nóminas y los auxiliares.
- `reports/taxes.py`: cédula, comparativa y Excel.
- `ui/pages/taxes.py`: pantalla.
- `reports/bank_book.py`: ubica el Excel de Bancos de cada empresa.
- `reports/resico.py`: retención del 1.25% a personas físicas RESICO.
- `ui/pages/vat.py`: sección «IVA» del menú, separada de «DIOT».
- `reports/vat_check.py` y `ui/pages/vat_check.py`: «Validar IVA».
- `reports/vat_preview.py` y `ui/pages/vat_preview.py`: «Previo de IVA».
- Lo cargado se guarda en `Documentos\SATDownloaderPro\Impuestos\RFC\AAAA-MM`.
