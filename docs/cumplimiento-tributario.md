# Cumplimiento tributario: SIRE, detracciones, retenciones y plazos

> Los porcentajes, montos mínimos y formatos de archivo son los vigentes a la fecha de esta versión (ver `domain/tax.py`). SUNAT los cambia por resolución: revísalos antes del cierre.

## SIRE: cuadre del Registro de Compras

1. En SUNAT Operaciones en Línea → SIRE → Registro de Compras → **Propuesta**, descarga la exportación del periodo (TXT o ZIP).
2. Impórtala y crúzala con lo registrado:

```bash
invoicebot sire import propuesta-202610.zip --period 2026-10 [--company 20601234565]
invoicebot sire reconcile --period 2026-10 --xlsx diferencias-202610.xlsx
```

O por la API: `POST /api/v1/sire/proposals` (multipart `file`, `period`) y `GET /api/v1/sire/reconciliation?period=2026-10&format=xlsx`.

La lectura usa los **encabezados** de la exportación (RUC del proveedor, tipo, serie, número, fecha, IGV, total, CAR), no posiciones fijas: sigue funcionando si SUNAT agrega columnas. Los números se comparan sin ceros a la izquierda.

| Resultado | Qué hacer |
| --- | --- |
| Coinciden | Nada: listos para aceptar la propuesta |
| Solo en SUNAT | Pedir el comprobante al proveedor (o buscarlo en el correo) |
| Solo en InvoiceBot | Revisar: otro periodo, anulado o aún no informado por el proveedor |
| Total, IGV o fecha distintos | Corregir el registro o pedir una nota al proveedor |

### Descarga programada y ajustes

Registra la empresa en InvoiceBot. Configura `INVOICEBOT_SIRE_RUC`, `INVOICEBOT_SIRE_CLIENT_ID`, `INVOICEBOT_SIRE_CLIENT_SECRET`, `INVOICEBOT_SIRE_USER` (usuario SOL sin el RUC) y `INVOICEBOT_SIRE_PASSWORD` para el proceso que descarga. Aísla la configuración de cada empresa. Evita guardar secretos en el repositorio, los argumentos o los parámetros de un trabajo.

```bash
invoicebot --json sire download --company 20601234565 --period 2026-10
# Solo para reanudar una solicitud pendiente, con su ticket real
invoicebot sire download --company 20601234565 --period 2026-10 --ticket 20260100000001
invoicebot sire reconcile --company 20601234565 --period 2026-10 --xlsx diferencias.xlsx
```

La descarga solicita un TXT, comprueba el ticket e importa un único archivo del ZIP. Se rechaza el lote si alguna fila tiene otro RUC adquirente o periodo. Al agotar la espera, reanuda con el ticket indicado. Repetir una importación crea otra propuesta. El bot no acepta, reemplaza ni presenta el registro.

Para automatizar, configura `INVOICEBOT_SCHEDULE_SIRE=0 7 2 * *` y el RUC en el programador. El día 2 a las 07:00 de la zona configurada se encola `sire.sync` para el mes anterior. El worker de la cola `sunat` necesita las credenciales para ese RUC. La tarea se puede ejecutar con `invoicebot enqueue sire.sync --wait`. No recibe parámetros y realiza un intento para evitar solicitar tickets repetidos. El programa viene desactivado. Consulta [SIRE Compras v29, servicios 5.1, 5.31, 5.32 y 5.34](https://cpe.sunat.gob.pe/sites/default/files/2026-10/Manual%20de%20servicios%20Web%20Api%20-%20SIRE_Compras%20v29.pdf). La integración se probó con respuestas simuladas.

Para corregir una factura ya anotada, revisa el registro generado y proporciona el ID local y el CAR original de 27 caracteres. Usa un directorio existente y un correlativo libre de 01 a 99. Por ejemplo, con datos de prueba

```bash
invoicebot sire adjustments 123=2010004721801F0010000001234 --company 20601234565 --period 2026-10 --sequence 1 --directory .
```

El TXT sigue el [anexo 12 y la tabla 13 del RCE](https://www.sunat.gob.pe/legislacion/superin/2022/anexo-040-2022.pdf). El campo 4 queda vacío y el 37 lleva el CAR que el operador debe cotejar con el registro original. Puedes repetir el argumento ID=CAR para más facturas. Indica `--classification 1` a `5` si corresponde el campo 33, con la misma clasificación para todo el archivo. Se admite una empresa operativa con contabilidad en soles, facturas nacionales 01 aprobadas en PEN con IGV destinado a operaciones gravadas, sin ISC ni anticipos. Quedan fuera las altas, eliminaciones y compras a no domiciliados. Antes de presentar, coteja la [estructura vigente](https://cpe.sunat.gob.pe/estructura-de-archivos) y valida el archivo en SIRE.

## Reverificación antes del cierre

La tarea `sunat.reverify` (día 3 de cada mes a las 7:00, `INVOICEBOT_SCHEDULE_REVERIFY`) vuelve a consultar en SUNAT todos los comprobantes del mes anterior: detecta los anulados después de recibidos y los RUC que pasaron a no habido.

## Consulta de RUC y padrones

El comando `taxpayers show` muestra la ficha de un proveedor en texto o JSON.

```bash
invoicebot taxpayers show 20100047218
invoicebot --json taxpayers show 20100047218
```

La API ofrece la misma ficha en `GET /api/v1/suppliers/{ruc}/tax-status` con el permiso `invoices:read`. Si la clave o la persona está limitada a ciertas empresas, solo se consideran sus comprobantes. Si ninguno corresponde al proveedor, la API devuelve `404`.

| Campo | Procedencia y vigencia |
| --- | --- |
| `sunat` | Estado del RUC, condición de domicilio y fecha UTC de la última verificación exitosa visible. Vale `null` si faltan datos o han pasado 24 horas. |
| `padron` | Condición de buen contribuyente y de agente de retención o percepción, con origen y fecha UTC de la última actualización local. Vale `null` si aún no hay registro. |

La consulta usa datos ya guardados. Para actualizarlos, usa `invoicebot verify-sunat --force --month AAAA-MM` con las credenciales de SUNAT configuradas y carga los padrones con `invoicebot taxpayers import-padron` o `invoicebot taxpayers set`. Cada comprobante se verifica de manera individual. Las retenciones y los pagos se calculan con los registros de SQL Server.

Con `INVOICEBOT_REDIS_URL`, la primera lectura guarda la ficha en Redis durante un máximo de 24 horas, sin extender la vigencia del dato de SUNAT. SQL Server determina en cada lectura qué verificación es visible y qué versión del padrón corresponde. Si Redis falla o la ficha está dañada, la consulta lee los datos de SQL Server. Usa un `INVOICEBOT_QUEUE_NAMESPACE` distinto para cada instalación que comparta Redis.

También puedes preparar la caché de un RUC desde la cola `sunat`. El resultado del trabajo omite los datos del proveedor.

```bash
invoicebot enqueue sunat.ruc_status --payload '{"ruc":"20100047218"}'
```

## Detracciones (SPOT)

```bash
invoicebot detractions pending                         # sujetas a detracción, sin constancia
invoicebot detractions payment-file 120 121 --lot 260001 -o D260001.txt [--company RUC]
invoicebot detractions deposit 120 --constancia 123456789 --date 2026-11-05 --amount 170
```

- El depósito va en **soles enteros** (redondeo sin decimales).
- **Regenera los lotes antiguos antes de usarlos.** La implementación anterior podía representar un importe incorrecto. El formato contrastado con el [instructivo SUNAT v3, apartado 5.3.1, caso 1](https://www.sunat.gob.pe/orientacion/Detracciones/InstructivoPagoMasivonuevaversionv3.pdf) es el del adquirente por internet, operación 01. Usa ASCII, cabecera de 68 bytes y detalles de 107, más CRLF por línea, con un máximo de 200 000 bytes. S/ 142 se escribe `000000000014200`. La cuenta tiene 11 dígitos. El perfil restringe boletas al bien 040. Verifica en el importador la cuenta, el código vigente, el periodo y la suma antes de autorizar un depósito. No se ha enviado dinero ni probado el cargador externo.
- `compliance.alerts` avisa (evento `detraction.pending`) las facturas autorizadas para pago con la detracción sin depositar.

## Retenciones del IGV (3 %)

Si la empresa es agente de retención (`invoicebot company add … --retention-agent`), el reporte calcula el 3 % de cada factura autorizada para pago:

```bash
invoicebot taxpayers import-padron buenos-contribuyentes.txt --kind good
invoicebot taxpayers import-padron agentes-retencion.txt --kind retention
invoicebot taxpayers set 20100047218 --perception-agent
invoicebot taxpayers retentions --month 2026-10 --company 20601234565
```

No se retiene si: la operación está sujeta a detracción, el proveedor es agente de retención, de percepción o buen contribuyente, el comprobante no es factura ni nota de débito, o el importe no supera S/ 700.

### Comprobante electrónico de retención

```bash
# Certificado temporal y datos ficticios, sin conexión
invoicebot taxpayers cre R001-1 --directory . --demo
# Único envío externo disponible, solo una muestra fija a SEE beta
invoicebot taxpayers cre R001-2 --directory . --demo --send-beta
# Firma local de un pago registrado. Sustituye 123 por el ID del pago.
invoicebot taxpayers cre R001-3 --directory . --payment-id 123
```

Usa un directorio privado, separado para pruebas y documentos de empresa. Para firmar un pago configura `INVOICEBOT_CRE_RUC`, `INVOICEBOT_CRE_PFX` (ruta al PKCS#12 montado en solo lectura) e `INVOICEBOT_CRE_PASSWORD` mediante secretos en el proceso de firma. Comprueba la titularidad del certificado y los padrones. Se exige factura 01 en PEN revisada, autorizada y pagada en un solo abono por el neto tras la retención. No se admiten pagos parciales.

El proceso crea el ZIP con el XML y comprueba su firma RSA-SHA256. La prueba beta usa un certificado temporal y guarda también el ZIP de la constancia si coinciden el nombre, la referencia y el código 0. La prueba carece de valor fiscal. El sistema no reserva correlativos entre instalaciones ni envía pagos de empresa a SUNAT. Consulta la [guía XML del CRE](https://orientacion.sunat.gob.pe/sites/default/files/inline-files/Guia_XML_Retencion_v1_2_0.pdf) y el [manual del SEE](https://cpe.sunat.gob.pe/sites/default/files/inline-files/manual_programador%20%281%29.pdf).

## Plazo del crédito fiscal

Un comprobante debe anotarse en el Registro de Compras dentro de los 12 periodos siguientes al de su emisión. `compliance.alerts` (días hábiles a las 8:00, `INVOICEBOT_SCHEDULE_COMPLIANCE`) publica `tax.annotation_deadline` para los comprobantes a menos de 60 días del límite que aún no aparecen en ninguna propuesta del SIRE importada. email-bot puede avisar a contabilidad con ese evento.
