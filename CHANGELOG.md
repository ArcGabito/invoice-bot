# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). El proyecto sigue [Semantic Versioning](https://semver.org/lang/es/).

## Sin publicar

### Añadido

- Propuesta RCE por ticket con programación opcional y ajustes posteriores para facturas en PEN.
- Firma local del CRE de pago íntegro y ensayo de una muestra ficticia en SEE beta.
- Sugerencia de cuenta por historial o IA en Revisión y exportación configurable de vouchers de provisión para Siscont.

- **Validar extracción** en el panel y `invoicebot verify-ai` en la CLI. La prueba usa una factura ficticia y admite exigir identidad administrada de Azure desde la CLI.
- [Ensayo local de operación con Docker](docs/operacion.md#ensayo-local-con-docker) para comprobar actualizaciones, escalado y restauración de SQL Server y de los archivos originales.
- Configuración web de Ollama, Azure AI Foundry y endpoints compatibles con Chat Completions, con prueba previa, API keys cifradas y recarga de los workers. La migración 012 guarda la configuración en SQL.
- Se retiró el SDK de Anthropic y la visión de Claude. Utiliza Tesseract para los escaneos.

- [Panel web de administración](docs/administracion.md) con indicadores, carga de documentos, gestión de accesos, trabajos y diagnóstico de IA.
- Prueba opcional de extracción con Ollama real. Configuración de Ollama, URL pública y subred de infraestructura en Azure Container Apps y GitHub Actions.
- [Ficha tributaria del proveedor](docs/cumplimiento-tributario.md#consulta-de-ruc-y-padrones) por CLI y API, con caché opcional de Redis, precarga por tarea y visibilidad por empresa.

### Corregido

- Archivo masivo SPOT del adquirente por internet. Regenera los lotes anteriores y revisa los importes antes de cargarlos.

- El panel ajusta el resumen a pantallas 16:9 y 16:10. La navegación muestra el nombre de cada sección. La bandeja reúne las incidencias con la selección y mantiene las acciones visibles al editar. En móvil, las tablas administrativas muestran las acciones debajo de los datos.
- La imagen de ejecución usa Debian 13 y excluye `pip` y `ensurepip` y sus copias de dependencias vulnerables. CI exige que Trivy apruebe la imagen antes de publicarla en GHCR.
- Compose fija la dirección y el puerto internos de la API aunque el archivo de configuración incluya los valores de desarrollo. Las credenciales administrativas de SQL se excluyen del entorno de la API y los workers.
- La importación reconoce padrones de dos columnas separados por `|`. Al registrar un proveedor, los indicadores sin marcar se devuelven como `false`.

## [1.1.0] - 2026-11-22

Plataforma empresarial: colas, multiempresa, cuentas por pagar de punta a punta, cumplimiento tributario, portal de proveedores y operación en producción. Plan completo en [ROADMAP.md](ROADMAP.md).

### Añadido

- **Operación en producción** ([guía](docs/operacion.md)): trazas OpenTelemetry opcionales (FastAPI, httpx, SQL Server y un span por trabajo, con `trace_id` en los logs JSON), límite de peticiones por clave o persona (`INVOICEBOT_API_RATE_PER_MINUTE`, 429 con `Retry-After`), reglas de alerta de Prometheus, Dependabot (uv, Docker, Actions), Trivy y SBOM SPDX en el CI, prueba de carga k6 y runbooks con SLO, RPO y RTO.
- **Colas con Redis (Dramatiq)**: el trabajo se reparte en tareas (`inbox.collect`, `documents.scan`, `documents.process`, `documents.retry`, `fx.fetch`, `sunat.verify`, `exports.monthly`, `db.backup`, `jobs.purge` y `bot.cycle`) en cuatro colas (`ingest`, `extract`, `sunat`, `default`). Nuevos comandos `invoicebot worker` (varias réplicas se reparten la cola), `invoicebot enqueue`, `invoicebot tasks` e `invoicebot jobs list|show|retry|cancel|run`.
- **Tabla `jobs`** (migración `006_jobs_and_schedules`): SQL Server es la fuente de verdad de cada trabajo (intentos, resultado, error, trabajo padre). Reintentos con espera exponencial (15 s, 30 s, 1 min… hasta 1 h), errores permanentes sin reintento, deduplicación mientras el trabajo está activo (`documents.process:<id>`) y claves de idempotencia.
- **Programador**: `invoicebot scheduler` (VPS) o `invoicebot schedule tick` (Container Apps Job, tarea de Windows) con expresiones cron en la zona de la empresa (`INVOICEBOT_SCHEDULE_COLLECT`, `_FX`, `_SUNAT`, `_RETRY`, `_EXPORT`, `_BACKUP`, `_PURGE`, `_CYCLE`). Tabla `schedules`; `schedule list|set|enable|disable`. Republica los trabajos que quedaron sin enviar (Redis caído) y los reintentos vencidos.
- **Límites de llamadas compartidos** entre todos los workers: `INVOICEBOT_AI_RATE_PER_MINUTE` (Claude, Ollama, visión) e `INVOICEBOT_SUNAT_RATE_PER_MINUTE`.
- API: `GET /api/v1/tasks`, `GET/POST /api/v1/jobs`, `GET /api/v1/jobs/{id}`, progreso en vivo por Server-Sent Events (`/api/v1/jobs/{id}/events`), `POST /api/v1/jobs/{id}/retry|cancel`, `GET /api/v1/schedules` y `GET /metrics` (Prometheus, con clave de lectura). Cabecera `Idempotency-Key` en `POST /api/v1/documents` y `POST /api/v1/jobs`.
- `INVOICEBOT_AUTO_MIGRATE=false` para que solo `invoicebot db migrate` (servicio `migrate`, Job `migrate`) cambie el esquema cuando hay varias réplicas.
- `invoicebot doctor` comprueba la cola y `invoicebot config` la muestra.
- **Multiempresa** (migración `007_companies_roles_audit`): tabla `companies`, `invoicebot company add|list|set`, `GET/POST /api/v1/companies`. Cada comprobante se asigna a la empresa de su RUC adquirente; si hay empresas y el adquirente no es ninguna, advertencia `CUSTOMER_NOT_A_COMPANY`.
- **Row-Level Security** de SQL Server sobre `invoices`: una persona o clave de API limitada a ciertas empresas no ve ni modifica comprobantes de las demás, en ninguna consulta (`SESSION_CONTEXT('invoicebot.companies')`).
- **Roles** `admin`, `accountant`, `approver`, `treasury` y `auditor` con permisos por endpoint (`invoicebot user add --role`, `user set-role`, `user companies`, `user email`). Claves de API con permisos finos (`--permissions`) y por empresa (`--company`). `GET /api/v1/auth/me` devuelve rol, permisos y empresas.
- **Inicio de sesión único** con Microsoft Entra ID, Google Workspace u otro proveedor OIDC (`INVOICEBOT_OIDC_*`): PKCE, `state` de un solo uso en SQL Server, `id_token` verificado con JWKS y nonce; vinculación por correo y alta automática opcional con un rol que no sea admin.
- **Cuentas por pagar** (migración `008_purchasing_approvals_events`, [guía](docs/cuentas-por-pagar.md)): órdenes de compra y recepciones (API, CSV), match a 2 y 3 vías con tolerancia y excepciones explicadas, búsqueda de la orden por `OrderReference`, guía de remisión o proveedor e importe, notas de crédito y débito aplicadas a su factura (`v_invoice_balances`), centro de costo de la orden y cuenta contable aprendida por proveedor, y aprobación automática de la revisión cuando la factura coincide (`INVOICEBOT_AUTO_APPROVE_MATCHED`).
- **Aprobación de pago** con matriz por niveles, monto en soles, empresa, centro de costo y proveedor; delegaciones; enlace de un clic de un solo uso; recordatorios y escalamiento por SLA (`approvals.remind`). `invoicebot approvals …` y `/api/v1/approvals`, `/api/v1/approval-rules`, `/api/v1/approval-delegations`.
- **Eventos y webhooks firmados** (outbox en la misma transacción, CloudEvents, HMAC-SHA256, reintentos): `invoicebot webhook add|list|remove|events`, `/api/v1/webhooks`, `/api/v1/events`.
- **Cumplimiento tributario** (migración `009_tax_compliance`, [guía](docs/cumplimiento-tributario.md)): importación de la propuesta del Registro de Compras del SIRE (TXT, CSV o ZIP, por encabezados) y cuadre con lo registrado (solo en SUNAT, solo en InvoiceBot, total, IGV o fecha distintos) con exportación a Excel; reverificación programada en SUNAT del mes anterior (`sunat.reverify`); detracciones pendientes, constancias de depósito y archivo de depósito masivo; reporte de retenciones del IGV con la condición tributaria de los proveedores (padrones); alertas de plazo del crédito fiscal y de detracciones sin depositar (`compliance.alerts`). `invoicebot sire|detractions|taxpayers …` y `/api/v1/sire/…`, `/api/v1/detractions/…`, `/api/v1/retentions`.
- **Contabilidad y pagos** (migración `010_accounting_payments`): asiento de provisión PCGE con destino por centro de costo (cuadrado también en dólares), exportación del diario en CSV, Excel y plantilla tipo Concar (`invoicebot accounting …`, `/api/v1/accounting/entries`); programación del pago al autorizarse (vencimiento o condición, neto de retención, detracción y notas de crédito); pagos confirmados por bank-bot con `POST /api/v1/payments` (idempotente por referencia) y rol `treasury` con permiso `payments:write`; eventos `invoice.received`, `invoice.rejected`, `invoice.payment_scheduled` e `invoice.paid` con el correo del proveedor.
- **Portal de proveedores** (migración `011_supplier_portal_kpis`, [guía](docs/portal-y-antifraude.md)): acceso con enlace mágico por correo (evento `portal.login_link` para email-bot, sin enumerar contactos), estado de cada comprobante y fecha de pago, subida de XML y PDF; contactos aprendidos del correo de origen o registrados a mano.
- **Antifraude**: advertencias `FRAUD_NEW_SUPPLIER_HIGH_AMOUNT`, `FRAUD_AMOUNT_OUT_OF_RANGE` y `FRAUD_FUZZY_DUPLICATE` antes del match (impiden la aprobación automática) y evento `invoice.fraud_alert`.
- **Indicadores**: `GET /api/v1/analytics/kpis` e `invoicebot kpis` (procesamiento sin intervención, tiempos de ciclo, costo de IA) y la vista `v_invoice_lifecycle` para Power BI.
- **SQLAlchemy 2.0 ORM** en todo el acceso a datos: modelos declarativos de las 33 tablas (`infrastructure/db/models.py`, generados con `sqlacodegen` y revisados) y repositorios con `select`/`insert`/`update`/`delete` en lugar de SQL en texto. Solo quedan en SQL lo propio de SQL Server: `sp_getapplock`, `BACKUP DATABASE`, la creación de la base y las migraciones T-SQL (RLS, triggers, índices filtrados). Una prueba comprueba que cada columna de los modelos exista en la base.
- **Auditoría**: triggers que guardan cada estado de `invoices` y `companies` (`invoice_changes`, `company_changes`) con quién hizo el cambio (persona, clave de API o trabajo). `invoicebot history <id>` y `GET /api/v1/invoices/{id}/history`.

### Cambiado

- Los usuarios existentes quedan con el rol `admin` (mismos permisos que en la 1.0).
- **uv**: `uv.lock`, `.python-version` (3.13) y grupo de dependencias `dev` (PEP 735). El Dockerfile instala con `uv sync --locked` y el CI usa `astral-sh/setup-uv`. `pip install -e .` sigue funcionando.
- Con la cola Redis, `POST /api/v1/documents` responde `202` con el trabajo y `POST /api/v1/runs` encola un `bot.cycle`. Sin Redis responden como antes.
- **Docker Compose**: servicios `api`, `worker` (ingest, sunat, default), `extractor` (OCR e IA, con más CPU), `scheduler`, `redis` (AOF, `noeviction`, contraseña) y `migrate` (perfil `tools`).
- **Bicep**: `mode=queue` (por defecto) crea Azure Managed Redis, Container Apps `worker` y `extractor` que escalan de 0 a N con KEDA según su lista en Redis, un Job programado `scheduler` y un Job manual `migrate`; `mode=cycle` mantiene el Job clásico. El workflow de despliegue ejecuta las migraciones y espera a que terminen.
- `/readyz` también comprueba la cola.

## [1.0.0] - 2026-11-21

Migración completa de Node.js/TypeScript a **Python 3.12+ con FastAPI**. La versión anterior queda en la etiqueta `v0.6.0-node`.

### Compatibilidad

- Mismas reglas de validación (`2026.10.3`), mismo prompt (`invoice-extraction/2026-10-31.3`) y mismo lector UBL (`ubl-2.1-sunat/2026-10-31.1`): los resultados son comparables con los de la 0.6.
- Mismo esquema de SQL Server (migraciones 1-4 idénticas): una base creada por la 0.6 se reconoce y se migra a la v5.
- Mismos comandos, opciones, códigos de salida, variables `INVOICEBOT_*` y columnas de exportación.
- Las contraseñas de los usuarios (scrypt) siguen siendo válidas.

### Añadido

- **API REST (FastAPI)** con documentación OpenAPI en `/docs`: facturas, bandeja de revisión, acciones de revisión, exportaciones, tipos de cambio, verificación en SUNAT, ciclos del bot y sondas `/healthz` y `/readyz`.
- `POST /api/v1/documents`: otros sistemas (email-bot, ERP, escáneres) envían comprobantes y se procesan al instante.
- **Claves de API** (`invoicebot apikey create|list|revoke`) con alcance `read` o `write`; migración `005_api_keys`. Los ciclos lanzados desde la API quedan en `bot_runs` con `trigger = api`.
- **Cadena de conexión de SSMS / ADO.NET** en `INVOICEBOT_DB_CONNECTION_STRING` (se traduce a ODBC), **seguridad integrada de Windows** (`INVOICEBOT_DB_AUTH=windows`, también instancias con nombre) e **identidad administrada de Azure** (`managed-identity`). `db init` puede dar acceso a una cuenta de servicio (`INVOICEBOT_DB_WINDOWS_LOGIN`).
- **Despliegue**: Dockerfile con ODBC 18 y Tesseract; Docker Compose para VPS (API, worker, SQL Server y Caddy con HTTPS); Bicep para Azure Container Apps (API) + Container Apps Job programado (ciclo RPA) + Azure SQL serverless + Azure Files; workflow de despliegue manual.
- Logs JSON (`INVOICEBOT_LOG_FORMAT=json`) para Log Analytics; `INVOICEBOT_RUN_PARTIAL_EXIT_CODE` para Jobs; `INVOICEBOT_TIMEZONE`.
- Solución de Visual Studio (`invoice-bot.slnx`) con proyecto de Python (`invoice-bot.pyproj`).
- CI: lint (ruff), tipos (mypy), pruebas contra SQL Server 2022, pruebas en Windows, imagen Docker, validación del Bicep y publicación de la imagen en GHCR.

### Cambiado

- Lectura de PDF con PDFium (pypdfium2) y OCR con Tesseract del sistema (pytesseract).
- La pantalla de revisión exige siempre usuario y contraseña (antes, en local, bastaba un token por ejecución). El HTTPS lo pone Azure Container Apps, Caddy u otro proxy; `INVOICEBOT_SERVE_TLS_CERT/_KEY` (PEM) para una VM sin proxy. El certificado `.pfx` ya no se admite: conviértelo a PEM.
- En Azure SQL Database, `backup` informa que las copias son automáticas en vez de fallar.

## [0.6.0] - 2026-10-31

### Añadido

- **Detracciones (SPOT)**: se leen del XML de SUNAT (código del catálogo 54, porcentaje, monto y cuenta del Banco de la Nación) y, en PDF, con la IA si el comprobante indica que está sujeto. Nuevas incidencias: `DETRACTION_INCOMPLETE`, `DETRACTION_RATE_MISMATCH` y `DETRACTION_AMOUNT_MISMATCH` (advertencias), y `DETRACTION_UNKNOWN_CODE` y `DETRACTION_BELOW_THRESHOLD` (informativas). Las tasas son las vigentes de SUNAT.
- **Tipo de cambio**: tabla `exchange_rates`; las facturas en otra moneda guardan el tipo de cambio venta de su fecha de emisión (o el último publicado hasta 10 días antes). Sin tipo de cambio quedan con la advertencia `FX_RATE_MISSING`, que se resuelve sola al cargarlo.
- `invoicebot run` descarga el tipo de cambio del día de SUNAT antes de escanear (`INVOICEBOT_FX_SUNAT`, `INVOICEBOT_FX_SUNAT_URL`, `INVOICEBOT_FX_TIMEOUT_MS`). Un fallo de SUNAT no detiene el ciclo.
- Comandos `invoicebot fx fetch`, `fx set`, `fx import` (CSV) y `fx list`. Los tipos de cambio cargados a mano o por CSV no se reemplazan con la descarga de SUNAT.
- Columnas nuevas al final del CSV y del Excel: `detraction_code`, `detraction_percent`, `detraction_amount`, `detraction_account`, `exchange_rate`, `exchange_rate_date`, `total_pen` y `net_payable`. La vista `v_invoices` también las incluye.
- Corregir la fecha de emisión o la moneda de una factura vuelve a buscar su tipo de cambio.
- **Lectura de correo**: `invoicebot run` descarga los comprobantes adjuntos (XML, PDF, fotos y el contenido de los ZIP) de los correos nuevos y los procesa en el mismo ciclo. Tres conectores de solo lectura, configurables en `.env` (`INVOICEBOT_MAIL_*`):
  - `imap`: Gmail con contraseña de aplicación, correo de hosting, Zoho o Yahoo.
  - `gmail`: API de Gmail con inicio de sesión del usuario, o cuenta de servicio con delegación de dominio en Google Workspace.
  - `graph`: Microsoft Graph para Outlook.com y Microsoft 365, con inicio de sesión del usuario (código de dispositivo) o permiso de aplicación.
- Comandos `invoicebot mail login`, `mail check`, `mail fetch` y `mail list`. Tabla `mail_messages`: cada mensaje se lee una vez y los que fallan se reintentan hasta `INVOICEBOT_MAX_ATTEMPTS`. Si el servidor rechaza las credenciales, el ciclo sigue y queda como parcial.
- **Modo empresa del correo**:
  - Microsoft 365 con **certificado** (`INVOICEBOT_MAIL_MS_CERT_FILE`, client assertion firmado) en vez de client secret.
  - **Ordenar el buzón** (opcional): `INVOICEBOT_MAIL_PROCESSED_FOLDER` y `INVOICEBOT_MAIL_REVIEW_FOLDER` mueven cada correo leído a su carpeta o etiqueta, creándola si no existe. Si falta el permiso de escritura, el correo queda registrado y se mueve en un ciclo posterior, sin descargarlo otra vez.
  - **Trazabilidad**: tabla `mail_attachments` (migración 4); `invoicebot show` y la pantalla de revisión muestran de qué correo vino cada factura.
  - Guía para TI: [docs/correo-empresa.md](docs/correo-empresa.md), con RBAC para aplicaciones de Exchange Online (acceso limitado al buzón de facturas) y la delegación de dominio de Google Workspace.
- Docker Compose guarda los adjuntos en el volumen de datos (`INVOICEBOT_MAIL_DIR=/app/data/correo`), porque la carpeta de entrada se monta como solo lectura; `run` escanea esa carpeta también.

### Cambiado

- Migraciones 2 (detracciones y tipo de cambio), 3 (correos leídos) y 4 (trazabilidad del correo) del esquema (se aplican con `invoicebot db migrate`, con copia previa automática).
- Versiones: reglas de validación `2026.10.3`, prompt `invoice-extraction/2026-10-31.3`, lector UBL `ubl-2.1-sunat/2026-10-31.1`.
- La fecha de vencimiento del XML se toma de cualquier término de pago que la tenga, no solo del primero.

## [0.5.0] - 2026-10-31

### Cambios incompatibles

- **La base de datos pasa de SQLite a SQL Server** (2019 o posterior; Express sirve). El bot y la pantalla de revisión pueden correr en equipos o contenedores distintos con la misma base de datos. Los datos de `data/invoicebot.db` **no se importan**: crea la base de datos con `invoicebot db init` y vuelve a escanear la carpeta de entrada (ver la guía de instalación). Las revisiones hechas en la 0.4 no se trasladan.
- El punto de entrada es `dist/cli/bin.js` (antes `bin/invoicebot.js`): la instalación de producción compila con `npm run build`. `npm start` sigue funcionando sin compilar.
- Las copias de seguridad son archivos `.bak` de SQL Server y `INVOICEBOT_BACKUP_DIR` es una ruta **del servidor de SQL Server** (vacía: la carpeta de copias por defecto de la instancia).

### Añadido

- Conexión con SQL Server (`INVOICEBOT_DB_SERVER`, `_PORT`, `_NAME`, `_USER`, `_PASSWORD`, `_ENCRYPT`, `_TRUST_CERT`, `_POOL_MAX`), cifrada por defecto, con mensajes que explican cómo resolver los fallos de conexión y de inicio de sesión.
- Comando `db`:
  - `db init` crea la base de datos (con `READ_COMMITTED_SNAPSHOT`) y el inicio de sesión de la aplicación como `db_owner` solo de esa base, con una cuenta de administrador que se usa solo en ese comando (`INVOICEBOT_DB_ADMIN_USER` / `_PASSWORD`);
  - `db migrate` aplica las migraciones pendientes, con copia previa;
  - `db status` muestra la versión del esquema sin cambiar nada.
- Copias con `BACKUP DATABASE … WITH COPY_ONLY, CHECKSUM`, comprobadas con `RESTORE VERIFYONLY`. `COPY_ONLY` no interfiere con las copias que TI tenga programadas. El archivo lleva el nombre de la base de datos (`invoicebot-AAAAMMDD-HHMMSS.bak` con el nombre por defecto), para que dos bases de la misma instancia no se pisen.
- Docker: `Dockerfile` (Node 24, usuario sin privilegios) y `docker-compose.yml` con SQL Server 2022, el ciclo del bot (`run --watch`) y la pantalla de revisión (`serve`), con reinicio automático. Guía para TI en `docs/instalacion-linux.md`.
- `scripts/dev/setup-local-sqlserver.ps1`: prepara un SQL Server instalado en Windows para desarrollar y ejecutar las pruebas (TCP, autenticación mixta, inicio de sesión `dbcreator` y `.env.test`).
- CI: las pruebas de integración corren contra un SQL Server real en GitHub Actions, con un inicio de sesión `dbcreator`, no `sa`. Se construye la imagen de Docker y se valida `docker-compose.yml`.
- Scripts `build`, `typecheck` y `test:unit`.

### Cambiado

- Todo el código y las pruebas pasan a TypeScript. Node 24 ejecuta los `.ts` directamente; `npm run build` compila a `dist/`.
- El candado de una sola ejecución de `run` usa `sp_getapplock` en SQL Server, en lugar del archivo `data/invoicebot.lock`: vale aunque el bot corra en varias máquinas, y SQL Server lo libera si el proceso muere.
- Las migraciones 001 a 007 de SQLite se sustituyen por un esquema inicial de SQL Server; cada migración se aplica en su propia transacción.
- `INVOICEBOT_DATA_DIR` solo guarda datos locales (OCR).
- La búsqueda de posibles duplicados y el guardado de la factura van en una misma transacción, con la clave de negocio reservada (`sp_getapplock`): dos copias del mismo comprobante procesadas a la vez, o por el bot y la pantalla de revisión, se detectan entre sí.
- `scripts/windows/register-scheduled-task.ps1` y la guía de la VM Windows usan `dist\cli\bin.js` y explican la conexión con SQL Server.

### Limitaciones conocidas

- La retención de copias solo borra las antiguas si InvoiceBot ve la carpeta de copias en la misma ruta que SQL Server (mismo equipo, ruta UNC compartida o el volumen de Docker Compose). Ninguna prueba automática lo verifica.

## [0.4.0] - 2026-10-31

### Añadido

- Instalación en una máquina virtual o un servidor, con guía para TI en `docs/instalacion-vm.md`.
- Pantalla de revisión en red (`INVOICEBOT_SERVE_HOST=0.0.0.0` o `serve --host`):
  - cada persona entra con su usuario y contraseña, y su usuario firma las revisiones en `review_actions`;
  - HTTPS con un `.pfx` (`INVOICEBOT_SERVE_TLS_PFX`) o un par PEM (`INVOICEBOT_SERVE_TLS_CERT` y `_KEY`). No arranca en red sin usuarios ni sin HTTPS, salvo detrás de un proxy declarado con `INVOICEBOT_SERVE_ALLOW_HTTP=true`;
  - sesión en cookie `HttpOnly`, `SameSite=Strict` y `Secure` (`__Host-`), con token antifalsificación en cada llamada y HSTS. Dura `INVOICEBOT_SERVE_SESSION_HOURS` (10 h por defecto) y se invalida al cerrar sesión, al cambiar la contraseña o al desactivar al usuario;
  - bloqueo de 15 minutos tras 5 intentos fallidos por usuario y por IP. Los accesos y los rechazos quedan en el log.
- Comando `user` (`add`, `list`, `reset-password`, `disable`, `enable`):
  - contraseñas con scrypt, de al menos 12 caracteres, generadas al azar si no se indican con `--password-stdin`;
  - tabla `users` (migración 007).
- `scripts/windows/register-scheduled-task.ps1`:
  - `-ServiceAccount` registra las tareas con una cuenta de servicio (gMSA o cuenta normal), para que corran sin sesión iniciada;
  - `-Serve` añade la pantalla de revisión, que arranca con Windows y se reinicia si se cae.
- `scripts/windows/new-review-certificate.ps1`: crea un certificado HTTPS autofirmado (`.pfx` y `.cer` para los PC de quienes revisan).
- `doctor` comprueba los usuarios y el certificado de la pantalla en red; `config` muestra su modo.

### Cambiado

- Ollama queda documentado como proveedor para desarrollo; en producción se usa Claude.

## [0.3.0] - 2026-10-31

### Añadido

- OCR para PDF escaneados y fotos (PNG, JPG), configurable con `INVOICEBOT_OCR_ENGINE`:
  - `tesseract` (por defecto): OCR local con Tesseract.js, sin internet. Los datos de español e inglés vienen como dependencias y se copian a `data/ocr/`; nunca se descargan. Los PDF se dibujan página a página (`INVOICEBOT_OCR_MAX_PAGES`, `INVOICEBOT_OCR_SCALE`) y las imágenes torcidas se enderezan antes de leerlas. El texto pasa luego al proveedor de IA, que recibe aviso de que viene de un OCR.
  - `claude`: la imagen o el PDF se envía a Claude, que lo lee con visión (límites de 5 MB por imagen y 30 MB por PDF). Queda registrado en `extraction_runs` como `anthropic-vision`.
  - `none`: sin OCR, como hasta ahora.
- Notas `OCR_SOURCE` (motor y confianza) y advertencia `OCR_LOW_CONFIDENCE` por debajo de `INVOICEBOT_OCR_MIN_CONFIDENCE` (70 % por defecto), para revisar esos datos contra la imagen.
- Los documentos en `needs_ocr` se reprocesan solos al activar el OCR. Si el OCR no encuentra texto, el documento sigue en `needs_ocr` con la explicación.
- `doctor` comprueba el motor de OCR elegido y `config` lo muestra.
- Pruebas con comprobantes escaneados y fotografiados generados (nítidos, torcidos, con manchas y en blanco) leídos con Tesseract real.

### Cambiado

- Versión del prompt `invoice-extraction/2026-10-31.2`: indica cómo tratar errores típicos del OCR y documentos adjuntos.

## [0.2.0] - 2026-10-30

### Añadido

- Lectura de comprobantes electrónicos SUNAT en XML UBL 2.1 (factura, boleta, nota de crédito y de débito) sin IA, con reparto de importes según el catálogo 05 de tributos y soporte de UTF-8 e ISO-8859-1.
- Vinculación del PDF con el mismo nombre que un XML ya extraído (representación impresa): no se envía a la IA.
- Reconocimiento de la constancia de recepción (CDR) de SUNAT y de XML que no son comprobantes: se omiten con su motivo.
- Columna `data_source` (`xml` o `ai`) en facturas y en el CSV; al exportar posibles duplicados se prefiere el XML.
- Copia de seguridad automática en `data/backups/` antes de migrar una base de datos con datos.
- `npm run samples` genera comprobantes ficticios, incluido un XML con su PDF y su CDR.
- Comando `verify-sunat`: consulta el servicio oficial de SUNAT (Consulta Integrada de Comprobante de Pago) para saber si cada comprobante está aceptado, anulado o no informado, y si el RUC emisor está activo y habido. Las respuestas generan incidencias `SUNAT_*` que recalculan el estado de la factura; cada consulta queda en `sunat_checks`.
- Columna `sunat_status` en facturas y en el CSV.
- `doctor` y `config` muestran la configuración de la API SUNAT (opcional).
- Verificación en SUNAT configurable: `INVOICEBOT_SUNAT_ENABLED` (interruptor general, desactivado por defecto), `INVOICEBOT_SUNAT_VERIFY_ON_SCAN` (verificar al terminar `scan`; anulable con `scan --no-verify-sunat` o forzable con `--verify-sunat`), tiempo de espera, pausa entre consultas y URLs propias para proxy o entorno de pruebas.
- Exportación a Excel (`export --xlsx` o `--format xlsx`, por defecto con `INVOICEBOT_EXPORT_FORMAT`): hoja _Facturas_ con importes numéricos, fechas reales y RUC/serie/número como texto, y hoja _Resumen_ por moneda y estado. Usa `write-excel-file` (mantenido, una sola dependencia, sin vulnerabilidades conocidas).
- Comando `run`: ciclo desatendido que reintenta fallos temporales, escanea `INVOICEBOT_INBOX_DIR`, verifica en SUNAT si está configurado, exporta el mes actual y el anterior (`INVOICEBOT_RUN_EXPORT`) y hace copia de seguridad cuando toca. `run --watch` lo repite cada `INVOICEBOT_RUN_INTERVAL_MINUTES`. Candado de una sola ejecución con recuperación de candados abandonados e historial en la tabla `bot_runs`, visible en `status`.
- `scripts/windows/register-scheduled-task.ps1`: registra o elimina la tarea programada de Windows (`-WhatIf` para simular).
- Comando `backup`: copia con `VACUUM INTO`, verificada con `integrity_check`, y retención configurable (`INVOICEBOT_BACKUP_*`).
- Logs en archivo, uno por día, con borrado tras `INVOICEBOT_LOG_RETENTION_DAYS` (`INVOICEBOT_LOG_DIR`).
- Columna `prepaid_amount` (anticipos) en facturas, CSV y Excel. Migración 004.
- Revisión humana: comandos `show`, `approve`, `reject`, `reopen`, `correct` y `resolve`, y pantalla web local `serve` (bandeja, datos editables, incidencias, documento original e historial). Aprobar con errores exige `--force` y una nota; rechazar exige un motivo; corregir revalida y recalcula duplicados. Auditoría completa en `review_actions` (migración 006), columna `review_status` en las exportaciones y opción global `--user`. Las facturas rechazadas no se exportan ni cuentan como duplicados.
- Facturas de proveedores del extranjero: tipo 91 (no domiciliado), columnas `supplier_tax_id` y `supplier_country` (migración 005), validaciones propias (sin RUC, serie SUNAT ni IGV; nota informativa sobre sus obligaciones), duplicados por identificador fiscal o nombre y exclusión de la verificación en SUNAT. Probado con 13 facturas reales de Cloudflare.
- Fechas con el mes en letras, en inglés o en español ("August 5, 2025", "5 de agosto de 2025"), y nombres de país convertidos a código ISO.

### Corregido

- Lectura de PDF: los guiones sin texto Unicode (frecuentes en facturas generadas con Stripe) llegaban como U+0000 y el número `IN-45946823` se leía `IN   45946823`; ahora se recuperan entre letras o dígitos y se descartan en otras posiciones. Los fragmentos de texto se unen según su posición en la página, sin espacios donde no los hay.
- Un comprobante con datos completos ya no se descarta solo porque el modelo responda `is_invoice=false`: se procesa con la advertencia `MODEL_DOUBTED_INVOICE` (caso real: una boleta electrónica bien leída).
- Prompt `2026-10-31.1`: facturas del exterior, `$0.00` como "0.00" y no null, y nunca texto en campos de importe.

- Las facturas con anticipos ya no dan un error falso de total: el XML trae `PrepaidAmount`, la IA lo extrae como `prepaid_amount` y la validación acepta el total con el anticipo descontado (o ya restado de la base, según el emisor).

- Ollama, tras probarlo con un modelo local real (`qwen3.5:4b`): los modelos con razonamiento tardaban más de 5 minutos y devolvían una respuesta vacía. Ahora se envía `think: false` (configurable con `INVOICEBOT_OLLAMA_THINK`), un contexto de 8192 tokens (`INVOICEBOT_OLLAMA_NUM_CTX`) y la respuesta se recibe en streaming, porque `fetch` de Node cortaba a los 5 minutos sin cabeceras. Resultado: unos 10 s por factura. Los mensajes de error explican si la respuesta quedó truncada o si el modelo solo razonó.
- Prompt de extracción `2026-10-30.1`: indica explícitamente cómo separar serie y número y que el tipo de comprobante es un código de dos dígitos; el modelo pequeño confundía la serie con el tipo.
- Modelo de Ollama por defecto: `qwen3.5:4b`, `INVOICEBOT_OLLAMA_TIMEOUT_MS` configurable y `doctor` lista los modelos disponibles si falta el configurado.

- Entre posibles duplicados sin XML, la exportación conserva el del primer documento registrado y no el que terminó antes de procesarse; antes el resultado podía variar según la concurrencia.

### Cambiado

- Migración 002: nuevo estado de documento `skipped`, método `xml` y campos `skip_reason` y `linked_document_id`. Las migraciones se ejecutan con las claves foráneas desactivadas y verifican la integridad al terminar.
- Migración 003: tabla `sunat_checks` y columnas `sunat_status` y `sunat_checked_at` en facturas. Volver a extraer una factura borra su estado de SUNAT para que se consulte de nuevo.

## [0.1.0] - 2026-10-28

### Añadido

- CLI `invoicebot` con los comandos `scan`, `status`, `export`, `duplicates`, `review`, `retry`, `doctor` y `config`, salida `--json` y códigos de salida documentados.
- Descubrimiento de PDF, PNG y JPG (opcionalmente recursivo), SHA-256 por streaming e idempotencia por contenido.
- Extracción de texto nativo de PDF con pdfjs-dist; los documentos sin texto quedan en `needs_ocr`.
- Extracción con IA mediante un esquema Zod: Claude (salida estructurada y fallback del servidor), Ollama local y proveedor simulado.
- Normalización de importes a céntimos sin coma flotante, fechas DD/MM/AAAA y monedas.
- Validación de RUC (módulo 11), fechas, moneda, serie, aritmética tributaria (gravadas, exoneradas, inafectas, descuentos, ICBPER) e IGV al 18 % o 10,5 %.
- Duplicados exactos (SHA-256 en varias rutas) y posibles (emisor, tipo, serie y número).
- SQLite con migraciones, WAL, claves foráneas, historial de extracciones e incidencias individuales.
- Reintentos limitados y recuperación de ejecuciones interrumpidas.
- Exportación CSV con filtros por mes, estado, proveedor y moneda.
- Pruebas unitarias, de integración y de CLI con Vitest; CI en GitHub Actions para Windows y Linux.
