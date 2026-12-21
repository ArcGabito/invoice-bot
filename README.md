# InvoiceBot

![Wallpaper](docs/WALLPAPER.png)

**Aplicación web de cuentas por pagar para empresas peruanas.** InvoiceBot se ejecuta en contenedores Linux. El equipo trabaja desde el navegador en [Administración](docs/administracion.md) (`/admin`), la bandeja de revisión (`/`) y el portal de proveedores (`/portal`).

Recibe comprobantes por correo, API, carga web o carpeta compartida. Lee XML UBL directamente y procesa PDF e imágenes mediante OCR e IA con Ollama, Azure AI Foundry o un endpoint compatible. Valida RUC, IGV, totales, detracciones y tipo de cambio, verifica el estado en SUNAT y detecta duplicados. Guarda la trazabilidad en SQL Server o Azure SQL y permite revisar los casos dudosos antes de exportarlos.

**Elige un destino para la misma imagen Linux** y sigue su guía.

| Entorno | Despliegue |
| --- | --- |
| [VPS Linux](docs/despliegue-vps.md) | Docker Compose con Redis, Caddy y perfiles opcionales para SQL Server y Ollama |
| [Azure Container Apps](docs/despliegue-azure.md) | Bicep con Azure SQL, identidad administrada, Azure Files y escalado de workers |
| [Kubernetes en otros proveedores](docs/despliegue-kubernetes.md) | Helm con servicios externos de datos y un volumen compartido |

En una instalación nueva configura `INVOICEBOT_BOOTSTRAP_TOKEN` en la API, aplica las migraciones y abre `https://tu-dominio/admin`. El asistente permite crear la primera cuenta. Después retira el secreto del despliegue.

**El problema que resuelve**: en un área contable, registrar cada comprobante de proveedor a mano (descargarlo del correo, teclear RUC, serie, importes, validar en SUNAT, calcular la detracción, convertir dólares) toma minutos por documento y es donde se cuelan los errores que luego observa SUNAT: facturas anuladas, RUC no habidos, IGV mal calculado, duplicados pagados dos veces.

## Estado de desarrollo sobre v1.1.0

La selección de IA en el panel requiere la migración 012 y una imagen construida con estos cambios. Se probó la extracción con Ollama y la [actualización y recuperación en Docker local](docs/operacion.md#ensayo-local-con-docker). Quedan pendientes la [prueba de Foundry con identidad administrada](docs/despliegue-azure.md#verificar-la-identidad-administrada) y la validación operativa en cada destino cloud.

La versión 1.0 es la migración completa a Python de la 0.6 (Node.js, etiqueta `v0.6.0-node`). Mismas reglas, mismos comandos, mismas variables de entorno y **mismo esquema de base de datos**: una instalación existente se actualiza sin perder datos ni contraseñas de usuarios.

| Funcionalidad | Estado |
| --- | --- |
| Escaneo de carpetas (XML, PDF, PNG, JPG), SHA-256 e idempotencia | ✅ |
| Comprobantes electrónicos SUNAT en XML UBL 2.1, sin IA; PDF vinculado a su XML; CDR omitido | ✅ |
| Extracción con IA: Ollama, Azure AI Foundry y Chat Completions con JSON Schema | ✅ |
| OCR de escaneos y fotos: Tesseract en el contenedor | ✅ |
| Validación: RUC (módulo 11), fechas, serie, aritmética tributaria, IGV 18 % y 10,5 % | ✅ |
| Proveedores del exterior (tipo 91), anticipos, detracciones (SPOT) y tipo de cambio de SUNAT | ✅ |
| Duplicados exactos y por clave de negocio, con candado en SQL Server | ✅ |
| Verificación en SUNAT (comprobante aceptado/anulado, RUC activo/habido) | ✅ |
| Lectura de correo: IMAP, Gmail / Google Workspace y Microsoft 365 (también modo empresa) | ✅ |
| Revisión humana: pantalla web y CLI para aprobar, corregir, rechazar, con auditoría | ✅ |
| Exportación a CSV y Excel con totales en soles y neto a pagar | ✅ |
| **API REST (FastAPI)** con OpenAPI, claves de API y subida de documentos | ✅ nuevo |
| Panel web para administrar usuarios, empresas, programaciones y trabajos | ✅ |
| Imagen Linux con Docker Compose, Bicep y Helm | ✅ |
| **Colas con Redis (Dramatiq)**: workers que escalan, reintentos con espera, idempotencia, programador cron | ✅ 1.1 |
| **Multiempresa** con Row-Level Security, **roles**, **inicio de sesión con Microsoft o Google** y auditoría de cambios ([guía](docs/seguridad-y-empresas.md)) | ✅ 1.1 |
| **Cuentas por pagar**: órdenes de compra, match a 2 y 3 vías, notas aplicadas, matriz de aprobación con enlace de un clic y webhooks firmados ([guía](docs/cuentas-por-pagar.md)) | ✅ 1.1 |
| **Contabilidad y pagos**: asiento PCGE (CSV, Excel, Concar), programación del pago neto, pagos confirmados por bank-bot y avisos al proveedor ([guía](docs/cuentas-por-pagar.md#5-contabilidad-y-pagos)) | ✅ 1.1 |
| **Portal de proveedores** con enlace mágico, **antifraude** e **indicadores** para Power BI ([guía](docs/portal-y-antifraude.md)) | ✅ 1.1 |
| **Operación**: OpenTelemetry, límites por clave, alertas, Dependabot, Trivy, SBOM y runbooks ([guía](docs/operacion.md)) | ✅ 1.1 |
| **Cumplimiento tributario**: cuadre con la propuesta del SIRE, reverificación antes del cierre, detracciones, retenciones y plazo del crédito fiscal ([guía](docs/cumplimiento-tributario.md)) | ✅ 1.1 |
| **uv** (`uv.lock`) para dependencias reproducibles en desarrollo, Docker y CI | ✅ 1.1 |

En [Revisión](docs/cuentas-por-pagar.md#sugerencia-de-cuenta) puedes pedir una cuenta a la IA y confirmarla. La CLI y la API exportan [asientos para Siscont](docs/cuentas-por-pagar.md#siscont). La [guía tributaria](docs/cumplimiento-tributario.md) explica cómo programar la propuesta SIRE, preparar ajustes, regenerar lotes SPOT y firmar retenciones. El único envío de CRE habilitado es el de una muestra ficticia a SUNAT beta.

Consulta el [plan por fases](ROADMAP.md) y las [pruebas sin presupuesto cloud](docs/despliegue-azure.md#validación-sin-presupuesto).

## Arquitectura

```text
           correo (IMAP/Gmail/Graph) ─┐                ┌──────────── Redis ────────────┐
 carpeta / OneDrive / Azure Files ────┼─► scheduler ──►│ ingest · extract · sunat ·    │
 otros sistemas ── POST /api/v1/documents ─► api ─────►│ default  (solo ids)           │
                                                       └───────┬───────────────────────┘
                                                               ▼
                                     worker (ingest, sunat, default) · extractor (extract)
               XML UBL ─► lector sin IA ─┐   normalizar → validar →           │
               PDF/foto ─► texto/OCR ─► IA ┘   duplicados → SUNAT → guardar ───► SQL Server / Azure SQL
                                                                              │  (fuente de verdad, tabla jobs)
             pantalla de revisión · API REST · Excel/CSV · Power BI (v_invoices)
```

Sin Redis (`INVOICEBOT_QUEUE_BACKEND=inline`), todo corre en un proceso con `invoicebot run`, como en la 1.0.

```text
src/invoicebot/
  domain/          reglas puras: normalización, validación, detracciones, SUNAT, duplicados
  application/     casos de uso: procesar, escanear, reintentar, revisar, exportar, ciclo RPA
  infrastructure/  SQL Server (SQLAlchemy 2.0 ORM), UBL, PDF (PDFium), OCR, Ollama/Foundry, SUNAT, correo, Excel, colas
  api/             FastAPI, panel web, bandeja de revisión, portal y autenticación
  cli.py           Typer para automatización, migraciones y mantenimiento
```

## Administración y despliegue

El [panel web](docs/administracion.md) incluye indicadores por empresa y mes, carga de comprobantes, registro de empresas, roles, restablecimiento de contraseñas, programación de tareas, reintentos y diagnóstico de IA. En **Servicios → Configurar IA** puedes elegir proveedor, URL, modelo y autenticación, probarlos y guardarlos para todos los workers. Consulta la [guía de IA](docs/administracion.md#configurar-la-ia). Las credenciales de infraestructura se gestionan en el entorno del despliegue.

La imagen se ejecuta con UID 10001 e incluye ODBC 18 y Tesseract con español. El mismo contenedor admite los comandos `serve`, `worker`, `scheduler`, `schedule tick`, `db migrate` y `run`. Los procesos comparten SQL, Redis y el volumen `/data`. Expón únicamente la aplicación web por HTTPS.

### Migrar una instalación anterior

Conserva la base y haz una copia antes de migrar. Para actualizar desde una versión con Claude, retira las variables de Anthropic y configura `INVOICEBOT_AI_PROVIDER=ollama` e `INVOICEBOT_OCR_ENGINE=tesseract`. Aplica la migración 012 para habilitar la configuración de IA compartida. Configura el acceso por TCP con `INVOICEBOT_DB_AUTH=sql` y credenciales propias del servicio o utiliza `managed-identity` en Azure. Traslada los directorios de entrada y exportaciones al almacenamiento persistente. Configura el correo como se indica en la [guía de buzones](docs/correo-empresa.md). Detén el programador anterior antes de arrancar el nuevo. Las cuentas existentes siguen siendo válidas y el asistente queda cerrado.

## CLI

| Comando | Función |
| --- | --- |
| `invoicebot scan ./facturas [--recursive] [--dry-run] [--verify-sunat]` | Procesa los documentos de una carpeta (o un archivo). |
| `invoicebot run [--watch] [--trigger scheduled]` | Ciclo desatendido: correo, tipo de cambio, reintentos, escaneo, SUNAT, exportación y copia. |
| `invoicebot serve [--host] [--port] [--workers]` | API REST y pantalla de revisión. |
| `invoicebot worker [--queues ingest,extract,sunat,default] [--threads 4]` | Atiende las colas de Redis (varias réplicas se reparten el trabajo). |
| `invoicebot scheduler` · `schedule tick` · `schedule list` · `schedule set/enable/disable` | Tareas programadas (`INVOICEBOT_SCHEDULE_*`, cron) y reintentos. |
| `invoicebot enqueue <tarea> [--payload JSON] [--wait]` · `tasks` | Encola una tarea; lista las disponibles. |
| `invoicebot jobs list [--status failed]` · `show` · `retry` · `cancel` · `run` | Trabajos en cola (tabla `jobs`). |
| `invoicebot status` · `review` · `duplicates` · `show <id>` | Consultas. |
| `invoicebot approve <id>` · `correct <id> campo=valor…` · `reject <id> -r motivo` · `reopen <id>` · `resolve <incidencia>` | Revisión con auditoría. |
| `invoicebot export --month 2026-10 --xlsx` | Exporta a Excel o CSV ([formato](docs/csv-format.md)). |
| `invoicebot retry --failed` · `retry --pending` | Reintentos y recuperación de ejecuciones interrumpidas. |
| `invoicebot --json verify-ai [--require-azure-identity]` | Valida ocho campos de una factura ficticia con la IA activa. La opción exige Foundry con identidad administrada. |
| `invoicebot verify-sunat [--month] [--force]` | Consulta integrada de SUNAT. |
| `invoicebot taxpayers show <ruc>` | [Estado reciente del RUC y padrones locales](docs/cumplimiento-tributario.md#consulta-de-ruc-y-padrones). |
| `invoicebot fx set 15/10/2026 3.750` · `fx fetch` · `fx import tc.csv` · `fx list` | Tipo de cambio. |
| `invoicebot mail check` · `mail fetch` · `mail list` · `mail login` | Correo ([modo empresa](docs/correo-empresa.md)). |
| `invoicebot user add [--role] [--email] [--company RUC]` · `list` · `set-role` · `companies` · `email` · `reset-password` · `disable` · `enable` | Usuarios, roles y empresas que ven. |
| `invoicebot apikey create <sistema> --scope write [--company RUC] [--permissions …]` · `list` · `revoke` | Claves de la API para otros sistemas. |
| `invoicebot company add <ruc> <razón social>` · `list` · `set` | Empresas (multiempresa). |
| `invoicebot history <id>` | Historial de cambios de una factura y quién los hizo. |
| `invoicebot purchasing import-orders` · `import-receipts` · `orders` · `match` | Órdenes de compra, recepciones y match. |
| `invoicebot approvals list` · `approve` · `reject` · `rules` · `rule-add` · `rule-remove` · `delegate` | Aprobación de pago. |
| `invoicebot webhook add` · `list` · `remove` · `events` | Webhooks firmados y eventos publicados. |
| `invoicebot accounting entries\|cost-center` · `payments payables\|schedule\|record` | Asientos contables y pagos. |
| `invoicebot sire import` · `reconcile` · `detractions pending\|deposit\|payment-file` · `taxpayers set\|import-padron\|retentions` | Cumplimiento tributario. |
| `invoicebot db init` · `db migrate` · `db status` · `backup [--list]` | Base de datos. |
| `invoicebot doctor` · `config` | Diagnóstico y configuración efectiva (sin secretos). |

Opciones globales: `--provider`, `--data-dir`, `--concurrency`, `--json` (salida para automatización), `--verbose`, `--user`.

Códigos de salida: `0` completado · `1` error general · `2` argumentos o configuración · `3` ejecución parcial (documentos fallidos o facturas con errores; configurable con `INVOICEBOT_RUN_PARTIAL_EXIT_CODE`).

## API REST

Documentación interactiva en `/docs` (OpenAPI). Autenticación:

- **Personas**: `POST /api/v1/auth/login` (o **Entrar con Microsoft/Google**, `/auth/oidc/login`) → cookie de sesión `HttpOnly`, `SameSite`, `Secure` con HTTPS; cada acción lleva la cabecera `X-CSRF-Token`. Bloqueo de 15 minutos tras 5 intentos fallidos. Cada persona tiene un rol y puede limitarse a ciertas empresas.
- **Sistemas**: `Authorization: Bearer ibk_…` o `X-API-Key: ibk_…` (`invoicebot apikey create`), con alcance `read`/`write` o permisos finos, y opcionalmente una sola empresa.

| Método y ruta | Uso |
| --- | --- |
| `POST /api/v1/documents` (multipart `files`) | Recibe comprobantes de otro sistema (el XML y su PDF juntos se vinculan). Con Redis responde `202` con el trabajo; sin Redis, `201` con el resumen. Admite `Idempotency-Key`. |
| `GET /api/v1/invoices?month=&validation_status=&q=` | Listado paginado. |
| `GET /api/v1/invoices/{id}` · `/document` | Detalle con incidencias, historial y correo de origen · archivo original. |
| `POST /api/v1/invoices/{id}/approve` · `correct` · `reject` · `reopen` · `POST /api/v1/issues/{id}/resolve` | Revisión. |
| `GET /api/v1/queue?view=pending` | Bandeja de revisión. |
| `GET /api/v1/exports?month=&format=xlsx` | Excel o CSV. |
| `GET/POST /api/v1/fx` | Tipos de cambio. |
| `POST /api/v1/sunat/verify` | Verificación en SUNAT. |
| `GET /api/v1/suppliers/{ruc}/tax-status` | Estado del RUC en las últimas 24 horas y condición tributaria local. |
| `GET/POST /api/v1/runs` | Historial y lanzamiento de ciclos (el candado de SQL Server evita dos a la vez). |
| `GET /api/v1/tasks` · `GET/POST /api/v1/jobs` · `GET /api/v1/jobs/{id}` · `/events` (SSE) · `POST …/retry` · `…/cancel` | Trabajos en cola y su progreso en vivo. |
| `GET /api/v1/schedules` | Programaciones y su próxima ejecución. |
| `GET/POST /api/v1/companies` · `GET /api/v1/invoices/{id}/history` · `GET /api/v1/auth/me` | Empresas, historial de cambios y permisos de quien llama. |
| `POST /api/v1/purchase-orders` · `POST /api/v1/goods-receipts` · `GET/POST /api/v1/invoices/{id}/match` · `PATCH …/accounting` | Compras, match y datos contables. |
| `GET /api/v1/approvals` · `POST …/{id}/approve\|reject` · `/api/v1/approval-rules` · `/approve/{token}` | Aprobación de pago (y enlace de un clic). |
| `/api/v1/webhooks` · `GET /api/v1/events` | Suscripciones y eventos (CloudEvents con firma HMAC). |
| `GET /healthz` · `GET /readyz` · `GET /metrics` | Sondas de vida y de disponibilidad (base de datos, esquema y cola) y métricas Prometheus (clave de lectura). |

```bash
curl -H "Authorization: Bearer $INVOICEBOT_API_KEY" \
  -F files=@F001-00001234.xml -F files=@F001-00001234.pdf \
  https://facturas.empresa.pe/api/v1/documents
```

## Cómo funciona

```text
scan → descubrir archivos → SHA-256 → ¿ya procesado? → sí: omitir
                                         ↓ no
        1.º XML UBL ─────→ leer datos (sin IA) ────────────┐   CDR → omitir
        2.º PDF → ¿hay un XML extraído con su mismo nombre? → sí: vincular (sin IA)
                                         ↓ no                  │
            texto del PDF → ¿suficiente? → no: OCR (Tesseract) │   sin texto legible → needs_ocr
                                         ↓ sí                  │
            LLM (JSON con esquema) ────────────────────────────┤
                                                               ↓
                normalizar → validar → duplicados de negocio → SQL Server (transacción) → resumen
```

- **XML primero**: los comprobantes electrónicos traen un XML UBL 2.1 con los datos exactos. Se lee sin IA (gratis y sin errores de interpretación) y los importes se reparten según el catálogo de tributos de SUNAT. La firma digital no se verifica.
- **La IA propone, el código decide**: si el modelo duda de que sea un comprobante pero extrajo tipo, número, emisor y total, se procesa con una advertencia para que una persona lo confirme.
- **Idempotencia**: cada archivo se identifica por su SHA-256; repetir un escaneo no duplica registros ni llamadas a la IA.
- **Concurrencia controlada**: `INVOICEBOT_CONCURRENCY` documentos a la vez; la búsqueda de duplicados y el guardado van en una transacción con la clave de negocio reservada (`sp_getapplock`).
- **Trazabilidad**: cada intento queda en `extraction_runs` (proveedor, modelo que respondió, versión del prompt o del lector, tokens, respuesta cruda); cada acción de revisión en `review_actions`; cada ciclo en `bot_runs`.
- **Varios procesos a la vez**: el bot, la API y otras réplicas comparten la base sin bloquearse (`READ_COMMITTED_SNAPSHOT`); un candado de sesión en SQL Server impide dos ciclos simultáneos aunque corran en contenedores distintos.
- **Actualizaciones seguras**: antes de aplicar una migración a una base con datos se hace una copia completa (salvo en Azure SQL, que tiene copias automáticas).

### Reglas de validación

| Regla | Severidad |
| --- | --- |
| Campos obligatorios: RUC emisor, tipo, serie, número, fecha, moneda, total | error |
| RUC del emisor: 11 dígitos, prefijo 10/15/16/17/20 y dígito de control | error |
| Fecha de emisión inexistente | error |
| Total ≠ base + IGV + ISC + ICBPER + otros (con descuentos y anticipos), fuera de la tolerancia | error |
| Importe ilegible o negativo; moneda que no es ISO 4217 | error |
| IGV que no corresponde al 18 % ni al 10,5 % de la base gravada | advertencia |
| Fecha futura, serie no SUNAT o de otro tipo de comprobante, RUC del cliente inválido | advertencia |
| Posible duplicado; comprobante del exterior con IGV o con RUC peruano | advertencia |
| Sin tipo de cambio para la fecha (`FX_RATE_MISSING`); detracción incompleta o mal calculada | advertencia |
| SUNAT: anulado, no autorizado o no informado | error |
| SUNAT: RUC no activo, domicilio no habido | advertencia |

> Validar matemáticamente un RUC **no** confirma que la empresa exista ni que el comprobante sea auténtico. Para eso está `invoicebot verify-sunat`.

## Seguridad y privacidad

Para comunicar una posible vulnerabilidad, sigue la [política de seguridad y el canal de reporte privado](SECURITY.md).

- `.env`, datos, exportaciones, logs y archivos PDF/PNG/JPG están en `.gitignore`: no subas facturas reales.
- Los secretos de despliegue se inyectan desde el entorno. Las claves de IA guardadas desde el panel se cifran en SQL con una [clave maestra separada](docs/administracion.md#destinos-y-claves). En Azure, la base usa identidad administrada.
- La conexión con SQL Server va cifrada; `INVOICEBOT_DB_TRUST_CERT=true` solo en una red de confianza.
- El XML se analiza con `defusedxml` (sin entidades externas); los adjuntos ZIP tienen límites de tamaño y de archivos; los nombres de archivo se sanean.
- El contenido de cada documento se envía al modelo delimitado como datos, con instrucciones de ignorar cualquier orden que contenga.
- Tesseract se ejecuta en el contenedor. Con Ollama el texto se envía al servidor de inferencia configurado.
- Pantalla de revisión: contraseñas con scrypt, sesiones con hash en la base, CSRF en cada acción, CSP estricta y el XML original servido como texto plano.

## Desarrollo en Linux

La [guía de contribución](CONTRIBUTING.md) explica cómo preparar el entorno, ejecutar las pruebas y abrir un PR hacia `main`.

Para trabajar en la interfaz, consulta [DESIGN.md](DESIGN.md). Incluye la paleta, la tipografía, las medidas y los estilos compartidos de administración y revisión.

Instala uv y el controlador ODBC 18. Ejecuta `uv sync --locked` para preparar Python 3.13. La herramienta `uv run invoicebot serve` permite depurar la API en el puerto 4317. Para un entorno completo sigue la guía de VPS con la imagen compilada localmente.

```bash
uv run pytest tests/unit        # sin SQL Server
uv run pytest                   # unitarias + integración contra un SQL Server real (y Redis si está)
uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy
```

Las pruebas de Redis (worker Dramatiq real) usan `INVOICEBOT_TEST_REDIS_URL` (p. ej. `redis://localhost:6379/15`) y un espacio de claves propio que borran al terminar. Las pruebas de integración crean y borran su propia base `invoicebot_test_<aleatorio>`. La conexión se lee de `INVOICEBOT_TEST_DB_CONNECTION_STRING` (también en formato SSMS) o de `INVOICEBOT_TEST_DB_SERVER`, `_PORT`, `_USER`, `_PASSWORD`, `_TRUST_CERT`, del entorno o de `.env.test`. En GitHub Actions corren contra un contenedor de SQL Server 2022.

## Licencia

[MIT](LICENSE.md) para el proyecto. La fuente Inter incluida se distribuye bajo [SIL Open Font License 1.1](src/invoicebot/api/static/fonts/OFL.txt).
