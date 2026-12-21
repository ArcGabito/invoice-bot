# Cuentas por pagar: órdenes de compra, match y aprobación de pago

```text
 ERP ── órdenes de compra ──┐        nota de ingreso / guía / conformidad ──┐
                            ▼                                                ▼
 comprobante ─► InvoiceBot ─► match a 2 o 3 vías ─► revisión ─► aprobación de pago ─► tesorería
                              (purchasing.match)    (contabilidad)  (matriz por niveles)   (bank-bot)
```

## 1. Órdenes de compra y recepciones

Los importes van **sin IGV**. Una orden sin empresa sirve para cualquier empresa (instalaciones de una sola empresa); con empresa, solo para esa.

Por la API (desde el ERP):

```bash
curl -X POST https://facturas.empresa.pe/api/v1/purchase-orders -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' -d '{
    "po_number": "OC-2026-001", "supplier_ruc": "20100047218", "company_ruc": "20601234565",
    "cost_center": "ADM", "requires_receipt": true,
    "lines": [{"line_no": 1, "item_code": "PAP-A4", "quantity": 10, "unit_price": 10.00}]
  }'

curl -X POST https://facturas.empresa.pe/api/v1/goods-receipts -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' -d '{
    "receipt_number": "NI-778", "supplier_ruc": "20100047218", "po_number": "OC-2026-001",
    "despatch_reference": "T001-55", "lines": [{"line_no": 1, "quantity": 10}]
  }'
```

O por CSV (una fila por línea):

```bash
invoicebot purchasing import-orders ordenes.csv     # company_ruc,po_number,supplier_ruc,currency,issue_date,cost_center,line_no,item_code,description,quantity,unit_price
invoicebot purchasing import-receipts recepciones.csv  # company_ruc,receipt_number,supplier_ruc,receipt_date,po_number,despatch_reference,line_no,quantity
invoicebot purchasing orders --supplier 20100047218
```

Una conformidad de servicio sin líneas lleva `amount` (valor sin IGV). Las guías de remisión electrónicas leídas por document-bot pueden llegar como recepciones por esta misma API.

## 2. Match

Cada comprobante guardado pasa por la tarea `purchasing.match`:

1. **Notas de crédito (07) y débito (08)** se aplican a la factura que citan (`BillingReference` del XML). El saldo de cada factura está en la vista `v_invoice_balances`.
2. **Orden de compra**: la que cita el XML (`OrderReference`), la de la guía que cita (`DespatchDocumentReference` = `despatch_reference` de una recepción) o, si el proveedor tiene una sola orden abierta con saldo suficiente, esa. También se vincula a mano: `invoicebot purchasing match <factura> --po OC-2026-001` o `POST /api/v1/invoices/{id}/match`.
3. **Match a 3 vías** si la orden exige recepción (`requires_receipt`), a 2 vías si no. Tolerancia: `INVOICEBOT_MATCH_TOLERANCE_PERCENT` (1 %) con un mínimo de `INVOICEBOT_MATCH_TOLERANCE_AMOUNT` (S/ 10).

| Excepción | Qué significa |
| --- | --- |
| `PO_NOT_RECEIVED` | La orden exige recepción y no hay ninguna |
| `PO_RECEIPT_EXCEEDED` | La factura supera lo recibido pendiente de facturar |
| `PO_AMOUNT_EXCEEDED` | La factura supera lo que queda por facturar de la orden |
| `PO_SUPPLIER_MISMATCH` · `PO_CURRENCY_MISMATCH` · `PO_NOT_OPEN` | Proveedor, moneda o estado de la orden |

Al registrar una recepción, las facturas de esa orden que no coincidían se vuelven a evaluar solas.

4. **Datos contables**: el centro de costo de la orden y la cuenta contable que contabilidad usó antes para ese proveedor (`PATCH /api/v1/invoices/{id}/accounting` aprende de cada corrección).
5. Con `INVOICEBOT_AUTO_APPROVE_MATCHED=true`, una factura **válida** que **coincide** con su orden aprueba la revisión sola (firma `invoicebot:match`): es el procesamiento sin intervención (STP).

## 3. Aprobación de pago

Empieza cuando la revisión queda aprobada. La **matriz** define niveles por monto (en soles, con el tipo de cambio de la factura), empresa, centro de costo y proveedor; por nivel gana la regla más específica.

```bash
# Hasta S/ 5 000: automático si coincide con la OC; si no, lo aprueba el jefe.
invoicebot approvals rule-add --level 1 --max 5000 --escalate-to jefe
# Desde S/ 5 000: jefe y luego gerente (SLA 24 h; si vence, pasa a la gerencia general).
invoicebot approvals rule-add --level 1 --min 5000 --approver jefe --sla-hours 24 --escalate-to gerente
invoicebot approvals rule-add --level 2 --min 5000 --approver gerente --escalate-to gerencia
invoicebot approvals rules
invoicebot approvals delegate jefe --to asistente --from 2026-12-20 --until 2027-01-05 --reason vacaciones
```

- Cada solicitud genera el evento `approval.requested` con un **enlace de un clic** (`INVOICEBOT_PUBLIC_URL/approve/<token>`, un solo uso, 7 días): email-bot lo envía por correo y la persona aprueba o rechaza sin iniciar sesión.
- También desde la API (`POST /api/v1/approvals/{id}/approve|reject`, rol `approver`) o la CLI.
- `approvals.remind` (cada hora, `INVOICEBOT_SCHEDULE_APPROVALS`) recuerda una vez lo vencido, con un enlace nuevo, y si sigue sin respuesta un día después lo escala a `escalate_to`.
- Estado final en `invoices.approval_status`: `approved` o `not_required` (se puede pagar) o `rejected`.

## 4. Eventos y webhooks

Los eventos se guardan en la misma transacción que el cambio (`outbox_events`) y se entregan a cada webhook suscrito con reintentos (15 s, 30 s, 1 min… hasta 8 intentos).

```bash
invoicebot webhook add email-bot https://email-bot.empresa.pe/hooks/invoicebot --events "approval.*,invoice.*"
invoicebot webhook events
```

| Evento | Cuándo |
| --- | --- |
| `invoice.matched` · `invoice.match_exception` | Resultado del match |
| `invoice.note_applied` | Nota de crédito o débito aplicada |
| `approval.requested` · `approval.reminder` · `approval.escalated` | Flujo de aprobación (incluyen `approve_url`) |
| `invoice.approved_for_payment` · `invoice.payment_rejected` | Resultado de la aprobación |

El cuerpo sigue CloudEvents 1.0. Para verificar la firma en el receptor:

```python
import hashlib, hmac

def valid(secret: str, headers, body: bytes) -> bool:
    stamp = headers["X-InvoiceBot-Timestamp"]
    expected = "sha256=" + hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(headers["X-InvoiceBot-Signature"], expected)
```

Usa `X-InvoiceBot-Delivery` para no procesar dos veces la misma entrega y rechaza marcas de tiempo de más de 5 minutos.

## 5. Contabilidad y pagos

### Asiento de provisión (PCGE)

Cada factura autorizada para pago genera su asiento:

| Cuenta | Debe | Haber |
| --- | --- | --- |
| Cuenta contable de la factura (o `INVOICEBOT_ACCOUNT_EXPENSE`, 6329) | base | |
| `INVOICEBOT_ACCOUNT_IGV` (40111) | IGV | |
| `INVOICEBOT_ACCOUNT_OTHER_TAXES` (6419) | ISC, ICBPER y otros | |
| `INVOICEBOT_ACCOUNT_PAYABLE` (4212) | | total |
| Destino del centro de costo (p. ej. 94) | base | |
| `INVOICEBOT_ACCOUNT_DESTINATION_CREDIT` (791) | | base |

Las notas de crédito invierten el asiento; en dólares se registra en soles con el tipo de cambio de la factura y el importe original. Si la conversión deja un céntimo de diferencia, va a la cuenta por pagar para que el asiento cuadre.

```bash
invoicebot accounting cost-center ADM "Administración" --destination 94
invoicebot accounting entries --month 2026-10 --format concar -o asientos-202610.xlsx
```

`GET /api/v1/accounting/entries?month=2026-10&format=json|csv|xlsx|concar|siscont` sirve al ERP (Vortex ERP, Odoo) o para importar en Concar. Las columnas de la plantilla tipo Concar están en `application/payables.py::CONCAR_COLUMNS`: revísalas con tu versión antes de importar.

### Sugerencia de cuenta

Abre una factura en **Revisión → Cuenta contable**. Escribe un concepto breve, por ejemplo «Internet de oficina», y pulsa **Sugerir cuenta**. Si ya hay una cuenta se respeta. Cuando hay historial se usa el del proveedor en esa empresa. En su ausencia se envían al proveedor de IA activo el concepto y el catálogo. Omite datos sensibles. Si no hay una opción adecuada el modelo puede abstenerse. Revisa la propuesta antes de pulsar **Asignar cuenta**. La confirmación mantiene el centro de costo y no sobrescribe una cuenta modificada por otra persona.

```bash
invoicebot --json accounting suggest 123 --concept "Internet de oficina"
```

El servicio `POST /api/v1/invoices/{id}/accounting/suggestion` recibe `{"concept":"Internet de oficina"}` y necesita permiso de revisión. La consulta no modifica la factura. Para confirmar desde la API, envía el código y `only_if_missing: true` al PATCH de contabilidad. Para adaptar la lista de ejemplo del [PCGE](https://mef.gob.pe/contenidos/conta_publ/pcge/PCGE_2019.pdf), define `INVOICEBOT_ACCOUNT_CATALOG` como objeto JSON de hasta 100 códigos numéricos y sus descripciones. Es un catálogo por instalación. Se utiliza el proveedor configurado en Servicios, con soporte de respuestas estructuradas. La inferencia remota puede generar cargos.

### Siscont

```bash
invoicebot accounting entries --month 2026-10 --format siscont -o vouApp.xlsx
```

El XLSX usa las 44 columnas A–AR de la [estructura de voucher publicada para vouApp](https://www.siscont.info/plantillas-excel/vouapp-planilla/), adaptada al asiento de provisión. Cada factura agrupa las líneas de un voucher cuadrado en soles o dólares. El código de proveedor es su RUC. Las columnas fiscales R–AR quedan vacías para evitar duplicar el libro de compras.

Configura `INVOICEBOT_SISCONT_ORIGIN` (dos caracteres, por defecto 01), `INVOICEBOT_SISCONT_FIRST` (1 a 99999) e `INVOICEBOT_SISCONT_SHEET` (por defecto vouApp). La exportación vuelve a empezar en el correlativo indicado cada vez. Usa credenciales de una sola empresa para exportar por API en instalaciones multiempresa. Comprueba en una copia de la empresa de Siscont el origen libre, cuentas, proveedores, centros de costo y correlativos. En Carga masiva → Importa desde Excel → Voucher, verifica el número de asientos y los totales por moneda antes de contabilizar. La importación en una versión concreta queda pendiente.

### Programación de pagos

Al quedar autorizada (`approved` o `not_required`), la tarea `payments.schedule` fija:

- la **fecha**: el vencimiento del comprobante o la emisión más `INVOICEBOT_PAYMENT_TERMS_DAYS` (30);
- el **importe neto**: total menos retención (si la empresa es agente), detracción y notas de crédito aplicadas.

Publica `invoice.payment_scheduled`: bank-bot la recibe como partida por pagar (o la consulta con `GET /api/v1/payables`).

### Confirmación del pago

bank-bot, al conciliar el cargo del extracto, llama a `POST /api/v1/payments` con una clave con permiso `payments:write` (rol `treasury` o alcance `write`):

```json
{"supplier_ruc": "20100047218", "series": "F001", "number": "900", "amount": 1144.60, "paid_on": "2026-11-14", "reference": "OP-778899"}
```

La factura pasa a `partial` o `paid` y se publica `invoice.paid`. Repetir el mismo `reference` no duplica el pago.

### Avisos al proveedor

`invoice.received` (acuse de recibo), `invoice.rejected` (con el motivo), `invoice.payment_scheduled` e `invoice.paid` llevan `supplier_email`: el correo desde el que llegó el comprobante. email-bot los usa para avisar al proveedor.
