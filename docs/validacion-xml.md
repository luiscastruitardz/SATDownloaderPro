# Validación de los XML recibidos

Cada XML recibido se valida al descargarse (WebService, Descarga masiva y descarga automática) y su resultado se ve
en «XML Descargados». La app solo señala: no cancela, no rechaza y no saca facturas de la DIOT.

## Estatus

| Estatus | Qué significa |
|---|---|
| OK | Pasó todas las reglas |
| Corregir | Incumple un requisito: hay que pedir la sustitución o el documento que falta |
| Revisar | Puede estar bien; lo decide el contador |
| OK con observaciones | Hay una diferencia que no cambia el mes del pago |
| OK (aceptada) | El contador la aceptó con una nota |
| Cancelado | Cancelada en el SAT y sin pago registrado |
| Sin validar | Emitidos: su validación es la segunda etapa |

El estatus se vuelve a calcular en cada lectura, porque cambia con los pagos, las cancelaciones y la lista 69-B.

## Ordenar la lista

Doble clic en un título ordena por esa columna; otro doble clic invierte el orden y el tercero lo quita. El orden se conserva al
cambiar de mes o de filtro, y el Excel sale igual que la lista.

## Autorizar OK

El botón «Autorizar OK» pide una nota y deja la factura como «OK (aceptada)».

Lo que dice «Revisar» se puede aceptar para una factura o para todas las del proveedor, incluidas las que lleguen.
Lo que dice «Corregir» se acepta factura por factura. Si después aparece otra falla, la factura vuelve a salir.
Se guarda en Documentos\SATDownloaderPro\Validación\RFC\aceptadas.json.

## Complementos contra contabilidad

De cada factura PPD se compara la fecha de pago y el importe del complemento con el pago registrado en contabilidad:

- La fecha es la del auxiliar de bancos, tarjetas o proveedores que trae el Excel de Bancos, no la del complemento.
- Si la factura tiene varios pagos se comparan todos, siempre que sumen lo mismo que la columna «Pagado» del control.
- Otra fecha del mismo mes es «OK con observaciones»: el visor del SAT solo toma en cuenta el mes. En otro mes es «Corregir», porque cambia el mes en que se acredita el IVA.
- Un complemento emitido después del día 5 también es «OK con observaciones», con la alerta «Actualizar visor»: el SAT lo agrega al mes del pago y hay que volver a descargar ese visor. La alerta se quita con «Autorizar OK». Si además tiene otra falla, manda el estatus de esa falla.
- Los importes de facturas en otra moneda no se comparan; las fechas sí.
- Al elegir una factura o un complemento, abajo se ve lo que dice cada uno, aunque coincidan.
- Si dos complementos pagan completa la misma factura, la incidencia es «Complemento repetido» y se dice cuáles son.

## Póliza

La columna «Póliza» trae la del registro y la del pago con su mes, según la hoja del control de pagos. No cambia el estatus.

- «Sin póliza»: factura o nota de crédito vigente que no tiene ninguna de las dos, o que todavía no está en el Excel.
- En los complementos es la póliza del pago de sus facturas.
- Queda vacía en las canceladas sin póliza, en los complementos de facturas de otro año y si no hay Excel de Bancos.
- El Excel busca la póliza por folio: si dos proveedores tienen el mismo folio, puede traer la del otro.

## De dónde salen los datos

- **XML** de Recibidos, del año elegido más el anterior y el siguiente.
- **Metadata** de recibidos: qué está cancelado. Sin ella se avisa que no se sabe.
- **Excel de Bancos** de la empresa: qué está pagado y cuándo. Solo se lee.
- **Lista 69-B y 69-B Bis** del SAT: se baja otra vez a los 7 días. Sin internet se usa la última copia.
- **Nombre, código postal y régimen de la empresa**: los que usa la mayoría de sus facturas recibidas.

## Límites

- El sello se comprueba contra el contenido y el certificado incluidos en el XML; no se consulta al SAT si el certificado sigue vigente.
- Se revisan los datos obligatorios, no todo el esquema ni los catálogos del Anexo 20: eso lo valida el PAC al timbrar.
- Sin el Excel de Bancos no se detectan las PPD pagadas sin complemento ni las canceladas ya pagadas.
- La tolerancia en importes es de $1.

## Clasificación de incidencias

La columna «Qué está mal» y su filtro usan estos nombres cortos. Al seleccionar una factura, abajo sale el detalle: el motivo
exacto con sus datos, el fundamento y qué pedir. El Excel trae las dos cosas.

| Qué está mal | Motivos que agrupa |
|---|---|
| Archivo no válido | No es un CFDI; Versión de CFDI no vigente; Sin timbre fiscal; Faltan datos obligatorios; El sello no corresponde al contenido |
| Cancelada y pagada | Cancelada en el SAT y pagada |
| No corresponde a la empresa | El receptor no es la empresa; Es una factura emitida por la empresa |
| Datos de la empresa erróneos | Nombre del receptor incorrecto; Código postal del receptor incorrecto; Régimen del receptor incorrecto |
| Uso del CFDI erróneo | Uso del CFDI sin efectos fiscales; Factura con uso «Devoluciones»; Nota de crédito con otro uso |
| Régimen del proveedor | Régimen del emisor no corresponde a su RFC; Proveedor con dos regímenes en el año |
| Pago en efectivo | Pago en efectivo mayor a $2,000; Combustible pagado en efectivo; Complemento de pago en efectivo mayor a $2,000 |
| Forma de pago errónea | PUE con forma de pago 99; PPD con forma de pago distinta de 99; Complemento con forma de pago 99 |
| Combustible sin complemento | Combustible sin complemento de hidrocarburos |
| Falta complemento de pago | PPD pagada sin complemento de pago |
| Complemento repetido | Complemento de pago repetido |
| Complemento erróneo | Los complementos suman más que la factura; Importe distinto al pagado en contabilidad; Complemento de una factura PUE |
| Actualizar visor | Complemento emitido después del día 5 |
| Complemento sin pago registrado | Complemento sin pago en contabilidad |
| Fecha de pago distinta | Fecha de pago en otro mes que contabilidad |
| Fecha distinta, mismo mes | Fecha de pago distinta a contabilidad |
| PUE pagada después | PUE pagada en un mes posterior |
| Pago mayor a la factura | En contabilidad se pagó más que la factura |
| Total o IVA erróneo | El total no cuadra; El IVA no corresponde a su tasa; Tasa de IVA inexistente |
| IVA de frontera | IVA del 8% de región fronteriza |
| Nota de crédito sin factura | Nota de crédito sin factura relacionada |
| Posible duplicada | Posible duplicada con otro proveedor |
| Pago de otro ejercicio | Factura y pago de distinto ejercicio |
| Falta retención | RESICO sin ISR del 1.25%; Posible servicio profesional sin retención; Arrendamiento sin ISR del 10%; Servicio de persona física RESICO sin IVA retenido; Comisión de persona física sin IVA retenido; Transporte de bienes sin IVA del 4%; Desperdicios sin IVA retenido |
| Retención errónea | RESICO con ISR distinto al 1.25%; Retención de ISR distinta al 10%; IVA retenido distinto de dos terceras partes |
| Proveedor en lista 69-B | Proveedor en la lista 69-B; Proveedor en la lista 69-B Bis |

## Reglas

### 1. Técnicas y de estructura

| Motivo | Estatus | Fundamento | Qué pedir |
|---|---|---|---|
| No es un CFDI | Corregir | CFF 29 | Descargue otra vez el XML. |
| Versión de CFDI no vigente | Corregir | CFF 29; Anexo 20 | Pida que la sustituyan por un CFDI 4.0. |
| Sin timbre fiscal | Corregir | CFF 29 | Pida el XML timbrado. |
| Faltan datos obligatorios | Corregir | CFF 29-A | Pida la sustitución de la factura con los datos completos. |
| El sello no corresponde al contenido | Corregir | CFF 29 | El archivo fue modificado: descárguelo del SAT y compárelo. |
| Cancelada en el SAT y pagada | Corregir | CFF 29-A | Registre el pago en la factura que la sustituye; si no hay, pídala. |

### 2. Emisor y receptor

| Motivo | Estatus | Fundamento | Qué pedir |
|---|---|---|---|
| El receptor no es la empresa | Corregir | CFF 29-A, fracción IV | No corresponde a la empresa: pida la factura a su nombre. |
| Es una factura emitida por la empresa | Corregir | CFF 29-A, fracción IV | Está guardada en Recibidos: va en Emitidos. |
| Nombre del receptor incorrecto | Corregir | CFF 29-A, fracción IV | Pida la sustitución con el nombre de la constancia de situación fiscal. |
| Código postal del receptor incorrecto | Corregir | CFF 29-A, fracción IV | Pida la sustitución con el código postal fiscal. |
| Régimen del receptor incorrecto | Corregir | CFF 29-A, fracción IV; Miscelánea 2026 | Pida la sustitución con el régimen de la empresa. |
| Uso del CFDI sin efectos fiscales | Corregir | Miscelánea 2026 | Pida la sustitución con el uso que corresponde. |
| Factura con uso «Devoluciones» | Revisar | Miscelánea 2026 | Confirme el uso; si es una compra, pida la sustitución. |
| Nota de crédito con otro uso | Revisar | Miscelánea 2026 | Lo usual es G02, devoluciones, descuentos o bonificaciones. |
| Régimen del emisor no corresponde a su RFC | Revisar | CFF 29-A, fracción I | Pida la constancia de situación fiscal del proveedor. |
| Proveedor con dos regímenes en el año | Revisar | LISR 113-E | Pida la constancia de situación fiscal del proveedor. |

### 3. Pago y forma de pago

| Motivo | Estatus | Fundamento | Qué pedir |
|---|---|---|---|
| Pago en efectivo mayor a $2,000 | Corregir | LISR 27, fracción III | Si se pagó con transferencia, cheque o tarjeta, pida corregir la forma de pago. |
| Combustible pagado en efectivo | Corregir | LISR 27, fracción III | Si se pagó con tarjeta o transferencia, pida corregir la forma de pago. |
| Combustible sin complemento de hidrocarburos | Corregir | LISR 27, fracción III; Miscelánea 2026 | Pida la sustitución con el complemento. |
| Complemento de pago en efectivo mayor a $2,000 | Corregir | LISR 27, fracción III | Pida corregir la forma de pago del complemento. |
| PUE con forma de pago 99 | Corregir | Miscelánea 2026 | Pida la sustitución con la forma de pago real, o como PPD si no se había pagado. |
| PPD con forma de pago distinta de 99 | Corregir | Miscelánea 2026 | Pida la sustitución con forma de pago 99. |
| PPD pagada sin complemento de pago | Corregir | Miscelánea 2026, regla 2.7.1.32 | Pida el complemento de pago. |
| Complemento de pago repetido | Corregir | Guía de llenado del complemento de pagos | Pida al proveedor que cancele uno de los dos y que confirme cuál queda vigente. |
| Los complementos suman más que la factura | Corregir | Guía de llenado del complemento de pagos | Pida la sustitución del complemento con el importe que se pagó. |
| Complemento con forma de pago 99 | Corregir | Guía de llenado del complemento de pagos | Pida corregir la forma de pago del complemento. |
| PUE pagada en un mes posterior | Revisar | Miscelánea 2026 | Debió ser PPD. Decida si pide la sustitución. |
| Complemento emitido después del día 5 | OK con observaciones | Miscelánea 2026, regla 2.7.1.32 | Vuelva a descargar el visor del mes del pago: el SAT lo actualiza con este complemento. Cuando lo haga, presione «Autorizar OK». |
| Complemento de una factura PUE | Revisar | Guía de llenado del complemento de pagos | La factura PUE no lleva complemento: revise que no se duplique el IVA. |
| Fecha de pago en otro mes que contabilidad | Corregir | LIVA 5, fracción III; Guía de llenado del complemento de pagos | Compare con el estado de cuenta: si el registro es correcto, pida la sustitución del complemento. El IVA se acredita en el mes del pago. |
| Importe distinto al pagado en contabilidad | Corregir | LIVA 5, fracción III; Guía de llenado del complemento de pagos | Compare con el estado de cuenta: si el registro es correcto, pida la sustitución del complemento. |
| Fecha de pago distinta a contabilidad | OK con observaciones | Guía de llenado del complemento de pagos | Nada: los dos son del mismo mes, que es lo que toma en cuenta el visor del SAT. |
| Complemento sin pago en contabilidad | Revisar | LIVA 5, fracción III | Revise si falta registrar el pago o si el complemento no corresponde. |
| En contabilidad se pagó más que la factura | Revisar | LIVA 5, fracción III | Revise si se pagó dos veces o si otro proveedor tiene una factura con el mismo folio. |

### 4. Comerciales e impuestos

| Motivo | Estatus | Fundamento | Qué pedir |
|---|---|---|---|
| El total no cuadra | Corregir | Anexo 20 | Pida la sustitución de la factura. |
| El IVA no corresponde a su tasa | Corregir | LIVA 5, fracción II | Pida la sustitución de la factura. |
| Tasa de IVA inexistente | Corregir | LIVA 1 y 2-A | Pida la sustitución de la factura. |
| IVA del 8% de región fronteriza | Revisar | Decreto de región fronteriza | Confirme que la operación fue en la frontera. |
| Nota de crédito sin factura relacionada | Revisar | Anexo 20 | Pida a qué factura corresponde. |
| Posible duplicada con otro proveedor | Revisar | LISR 27, fracción IV | Compare las dos facturas antes de acreditar. |
| Factura y pago de distinto ejercicio | Revisar | LISR 27, fracciones VIII y XVIII | Decida en qué ejercicio se deduce. |

### 5. Retenciones

| Motivo | Estatus | Fundamento | Qué pedir |
|---|---|---|---|
| RESICO sin ISR del 1.25% | Corregir | LISR 113-J y 27, fracción V | Pida la sustitución con la retención. |
| RESICO con ISR distinto al 1.25% | Corregir | LISR 113-J y 27, fracción V | Pida la sustitución con la retención correcta. |
| Posible servicio profesional sin retención | Revisar | LISR 106; LIVA 1-A, fracción II a) | Si es servicio profesional, pida la sustitución con ISR del 10% e IVA de dos terceras partes. |
| Arrendamiento sin ISR del 10% | Corregir | LISR 116; LIVA 1-A, fracción II a) | Pida la sustitución con las retenciones. |
| Retención de ISR distinta al 10% | Revisar | LISR 106 y 116 | Revise la base de la retención. |
| IVA retenido distinto de dos terceras partes | Revisar | LIVA 1-A; Reglamento 3, fracción I | Revise la retención. |
| Servicio de persona física RESICO sin IVA retenido | Revisar | LIVA 1-A, fracción II a); Reglamento 3, fracción I | Si es servicio personal independiente, pida la sustitución con la retención. |
| Comisión de persona física sin IVA retenido | Revisar | LIVA 1-A, fracción II d); Reglamento 3, fracción I | Si es comisionista, pida la sustitución con la retención. |
| Transporte de bienes sin IVA del 4% | Revisar | LIVA 1-A, fracción II c); Reglamento 3, fracción II | Si es autotransporte de bienes, pida la sustitución con la retención. |
| Desperdicios sin IVA retenido | Revisar | LIVA 1-A, fracción II b) | Si se compró desperdicio como insumo o para venderlo, pida la retención. |

### 6. EFOS (69-B)

| Motivo | Estatus | Fundamento | Qué pedir |
|---|---|---|---|
| Proveedor en la lista 69-B | Corregir | CFF 69-B | No acredite ni deduzca hasta revisar el caso; reúna el contrato, la entrega y el pago. |
| Proveedor en la lista 69-B Bis | Corregir | CFF 69-B Bis | Revise el caso antes de acreditar. |
