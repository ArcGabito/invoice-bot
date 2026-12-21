# Despliegue en un VPS (Docker Compose)

Para un VPS Linux (DigitalOcean, Hetzner, Contabo, un servidor de la oficina…) con Docker y Docker Compose v2. También sirve con Dokploy o Coolify, que leen el mismo `docker-compose.yml`.

| Servicio | Qué hace | Perfil |
| --- | --- | --- |
| `api` | Panel, API REST y bandeja de revisión en `127.0.0.1:8000` | siempre |
| `worker` | Colas `ingest`, `sunat` y `default`: correo, carpeta de entrada, SUNAT, tipo de cambio, exportaciones, copias | siempre |
| `extractor` | Cola `extract`: lectura de cada documento (XML, PDF, OCR, IA). Más CPU y memoria | siempre |
| `scheduler` | Tareas programadas (`INVOICEBOT_SCHEDULE_*`) y reintentos vencidos | siempre |
| `redis` | Colas, límites de llamadas compartidos y caché (AOF, sin desalojo) | siempre |
| `migrate` | Aplica las migraciones y termina | `tools` (`docker compose run --rm migrate`) |
| `sqlserver` | SQL Server 2022 Express en el mismo VPS | `sql` |
| `ollama` | Inferencia privada opcional con volumen de modelos | `ollama` |
| `caddy` | HTTPS automático (Let's Encrypt) delante de la API | `proxy` |

```text
 correo · carpeta · API ─► api / scheduler ──encolan──► redis ──► worker (ingest, sunat, default)
                                                          └─────► extractor (extract) ─► SQL Server
```

## Instalación

```bash
git clone https://github.com/ArcGabito/invoice-bot.git && cd invoice-bot
install -m 600 .env.example .env
nano .env     # ver abajo
mkdir -p inbox exports && sudo chown -R 10001:0 inbox exports
```

Valores mínimos en `.env`:

```dotenv
INVOICEBOT_AI_PROVIDER=ollama
INVOICEBOT_OLLAMA_URL=http://ollama:11434
# Redis del propio compose (la URL la arma docker-compose.yml)
REDIS_PASSWORD=una-clave-larga-y-aleatoria
# SQL Server en el mismo VPS (perfil sql)
MSSQL_SA_PASSWORD=Una-Clave-Larga-2026!
INVOICEBOT_DB_SERVER=sqlserver
INVOICEBOT_DB_AUTH=sql
INVOICEBOT_DB_USER=invoicebot_app
INVOICEBOT_DB_PASSWORD=Otra-Clave-Larga-2026!
INVOICEBOT_DB_TRUST_CERT=true          # certificado autofirmado del contenedor, red interna de Docker
INVOICEBOT_DB_ADMIN_USER=sa            # solo para `db init`; bórralo después
INVOICEBOT_DB_ADMIN_PASSWORD=Una-Clave-Larga-2026!
# Código de instalación generado con openssl rand -hex 32. Retíralo tras el alta web.
INVOICEBOT_BOOTSTRAP_TOKEN=<codigo-aleatorio>
# HTTPS (perfil proxy)
INVOICEBOT_DOMAIN=facturas.empresa.pe
INVOICEBOT_PUBLIC_URL=https://facturas.empresa.pe
INVOICEBOT_SERVE_COOKIE_SECURE=true
# Excel del mes cada mañana
INVOICEBOT_RUN_EXPORT=xlsx
```

Para usar la versión del código local antes de publicarla, define `INVOICEBOT_IMAGE=invoicebot:local` en `.env` y ejecuta `docker compose build api`. Todos los procesos usan esa imagen. En un VPS con registro de imágenes, selecciona una etiqueta publicada y verificada.

Para usar un Ollama externo al VPS, indica los valores de tu servicio privado. También puedes elegir [Azure AI Foundry desde el panel](administracion.md#configurar-la-ia). Comprueba que la URL sea accesible desde los contenedores de API y extracción. `127.0.0.1` dentro de cada contenedor corresponde al propio contenedor.

```dotenv
INVOICEBOT_AI_PROVIDER=ollama
INVOICEBOT_OLLAMA_URL=http://ollama.red-interna:11434
INVOICEBOT_OLLAMA_MODEL=qwen3.5:4b
INVOICEBOT_OLLAMA_THINK=false
```

Para alojar la IA en el propio VPS Linux, usa `INVOICEBOT_AI_PROVIDER=ollama` e `INVOICEBOT_OLLAMA_URL=http://ollama:11434`. Incluye `--profile ollama` en los arranques del conjunto. El servicio mantiene los modelos en un volumen y no publica el puerto de inferencia. Comprueba primero la memoria y el espacio disponibles para el modelo.

```bash
docker compose --profile ollama up -d --wait ollama
docker compose exec ollama ollama pull qwen3.5:4b
```

## Arranque inicial

```bash
docker compose --profile sql up -d --wait sqlserver redis
# Volumen de copias local. El proceso de SQL Server debe poder escribir en él.
docker compose --profile sql exec -T -u root sqlserver chown mssql:mssql /var/opt/mssql/backup
docker compose run --rm migrate db init
# Retira INVOICEBOT_DB_ADMIN_USER y _PASSWORD del .env tras la inicialización.
docker compose --profile sql --profile proxy up -d
docker compose logs -f worker extractor scheduler
```

Abre el [panel de administración](administracion.md) en `https://facturas.empresa.pe/admin` e introduce el código de instalación para crear tu cuenta. Retira `INVOICEBOT_BOOTSTRAP_TOKEN` del archivo y ejecuta `docker compose up -d api`. Si conservas un archivo de configuración antiguo, revisa `INVOICEBOT_FORWARDED_ALLOW_IPS`. Debe aceptar las cabeceras del proxy HTTPS de confianza. Mantén el puerto 8000 en loopback y controla qué contenedores acceden a la red de la API.

La bandeja de revisión está en `/`. Verifica `/readyz` y procesa un lote de prueba antes de conectar el correo corporativo. El DNS del dominio debe apuntar al VPS y los puertos 80 y 443 deben estar abiertos. Redis y SQL Server no publican puertos fuera del VPS.

## Escalar

Cada réplica de `extractor` procesa `INVOICEBOT_WORKER_THREADS` documentos a la vez; las réplicas se reparten la cola sin duplicar trabajo.

```bash
docker compose up -d --scale extractor=3 --scale worker=2
```

Para no exceder el plan de la IA o el límite de SUNAT entre todas las réplicas, usa `INVOICEBOT_AI_RATE_PER_MINUTE` e `INVOICEBOT_SUNAT_RATE_PER_MINUTE` (el contador está en Redis). Con varias réplicas de la API no hace falta nada: no guarda estado.

## Trabajos y programación

Desde **Administración → Trabajos** se pueden editar horarios, pausar tareas, reintentar y cancelar. La CLI también permite automatizar operaciones.

```bash
docker compose exec api invoicebot schedule list        # programaciones y próxima ejecución
docker compose exec api invoicebot jobs list --status failed
docker compose exec api invoicebot jobs show 123
docker compose exec api invoicebot jobs retry 123
docker compose exec api invoicebot enqueue sunat.verify --payload '{"month": "2026-10"}'
```

Cada trabajo queda en la tabla `jobs` de SQL Server (intentos, resultado, error). Si Redis se reinicia, el programador vuelve a publicar los trabajos que quedaron sin enviar. Las métricas para Prometheus están en `GET /metrics` (con una clave de API de lectura).

## Con un SQL Server o Azure SQL existente

Omite el perfil `sql` y la creación inicial con `db init`. Con la base y la cuenta ya creadas, ejecuta `docker compose run --rm migrate` antes de levantar la API. Define `INVOICEBOT_DB_SERVER`, `INVOICEBOT_DB_PORT`, `INVOICEBOT_DB_USER` e `INVOICEBOT_DB_PASSWORD` (y `INVOICEBOT_DB_TRUST_CERT=false` si el servidor tiene un certificado válido, como Azure SQL).

## Carpeta de entrada

`./inbox` del VPS se monta en `/data/inbox`. Los comprobantes pueden llegar por:

- el **correo** (`INVOICEBOT_MAIL_PROVIDER`), que se lee con la tarea `inbox.collect`;
- la **API** (`POST /api/v1/documents`), desde email-bot, el ERP o un escáner: responde `202` con el trabajo (`GET /api/v1/jobs/{id}`);
- copia directa (SFTP, `rclone` desde OneDrive/SharePoint/Google Drive, Syncthing).

## Actualizar

Puedes [ensayar la actualización y la recuperación con datos sintéticos](operacion.md#ensayo-local-con-docker) en un host Docker de pruebas antes de cambiar la imagen del VPS.

```bash
git pull
docker compose pull            # o: docker compose build
docker compose run --rm migrate
docker compose --profile sql --profile proxy up -d
```

`migrate` hace una copia de seguridad antes de aplicar migraciones (volumen `sqlserver-backups`). Los workers reciben SIGTERM y terminan el trabajo en curso (hasta 2 minutos) antes de reiniciarse.

Si SQL Server rechaza la escritura, revisa el propietario del volumen de copias como en el arranque inicial. Si falla durante `RESTORE VERIFYONLY` por falta de permiso `CREATE DATABASE`, pide a TI una cuenta para migraciones con permisos de verificación. Puedes sustituir el paso `docker compose run --rm migrate` por el siguiente comando con `INVOICEBOT_DB_ADMIN_USER` y `INVOICEBOT_DB_ADMIN_PASSWORD` definidos temporalmente en el entorno de Compose. Retíralos al terminar. Conserva los permisos habituales de la aplicación.

```bash
docker compose run --rm -T --entrypoint sh migrate -ec '
  export INVOICEBOT_DB_USER="${INVOICEBOT_DB_ADMIN_USER:?}"
  export INVOICEBOT_DB_PASSWORD="${INVOICEBOT_DB_ADMIN_PASSWORD:?}"
  exec invoicebot db migrate'
```

## Copias de seguridad

Comprueba la tarea de copia con la cuenta de servicio antes de confiar en ella. Si la política de SQL Server impide verificar las copias con esa cuenta, encarga las copias y su verificación a un proceso administrado por TI.

La tarea `db.backup` hace `BACKUP DATABASE … WITH COPY_ONLY, CHECKSUM` según `INVOICEBOT_SCHEDULE_BACKUP` y conserva `INVOICEBOT_BACKUP_RETENTION`. Llévalas fuera del VPS:

```bash
docker run --rm -v invoice-bot_sqlserver-backups:/b -v "$PWD":/out busybox sh -c 'cp /b/*.bak /out/'
```

Redis guarda sus datos en el volumen `redis-data` (AOF), pero no hace falta respaldarlo: la fuente de verdad de cada trabajo es SQL Server.
