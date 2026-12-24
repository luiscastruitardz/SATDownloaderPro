# Posibles facturas duplicadas entre proveedores

Busca dos proveedores distintos con facturas vigentes por lo mismo, para revisarlo **antes** de acreditar
el IVA. Son coincidencias, no conclusiones: la app no cambia decisiones de la DIOT ni cancela nada.

## Señales

| Señal | Qué compara |
|---|---|
| Pago a otro proveedor | El pago de un complemento contra las salidas del banco de ese día |
| Suma de varias | El total de una factura contra la suma de las de otro proveedor, pagadas o emitidas el mismo día |
| Mismo importe | Facturas con el mismo total, una contra una |
| Mismo importe, cada una con su pago | Igual, pero el control de pagos muestra dos pagos en días distintos: suele ser un precio que se repite. Solo queda en el Excel |

## Criterios para no llenar de avisos

- Solo CFDI vigentes según la metadata y con menos de 180 días entre uno y otro. Sin metadata se toman como vigentes y se avisa.
- Una sola coincidencia se informa desde $10,000 si el total trae centavos y desde $50,000 si son pesos cerrados.
- Las facturas menores se informan si se repiten 3 importes distintos que sumen $10,000 o más; si son pesos
  cerrados, además debe coincidir la mitad de lo que facturó uno de los dos en esos meses.
- Las sumas se buscan desde $50,000, con 20 centavos de tolerancia, y se liga el grupo más cercano a la fecha de pago.
- En el banco se busca primero el pago al proveedor del complemento en ±5 días. Solo se avisa si el total salió
  a un beneficiario que se reconoce, sin duda, como otro proveedor.

## De dónde salen los datos

XML y metadata de recibidos, y el control de pagos del Excel de Bancos de la empresa. El banco es cualquier hoja de ese
Excel con las columnas Fecha, Descripción y Cargo; el beneficiario se lee de los SPEI y traspasos como los
escribe Banregio. Sin ese archivo solo se comparan facturas.

Una misma operación puede salir en varias señales: los importes no se suman entre sí.

## Dónde se ve

- «Reportes» › «Posibles facturas duplicadas entre proveedores»: resumen en pantalla y Excel.
- «DIOT»: aviso al cargar el mes y en la hoja «Revisar» del Excel.

Código en `reports/duplicates.py`; pruebas en `tests/test_duplicates.py`.
