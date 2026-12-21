# Operación en producción

## Objetivos de servicio (SLO)

| SLO | Objetivo | Cómo se mide |
| --- | --- | --- |
| Disponibilidad de la API | 99,5 % mensual | `up{job="invoicebot"}` y `/readyz` |
| Latencia de consultas | p95 < 500 ms | Trazas de FastAPI (OpenTelemetry) o `deploy/load/k6-api.js` |
| Recepción de documentos | p95 < 1,5 s (solo guarda y encola) | Ídem |
| Comprobante validado | 95 % en menos de 10 min desde que llega | `v_invoice_lifecycle` (`received_at` → revisión) |
| Trabajos fallidos | < 1 % por día | `invoicebot_jobs{status="failed"}` |

## Observabilidad

- **Métricas**: `GET /metrics` (Prometheus, con una clave de API de lectura). Reglas de alerta en `deploy/monitoring/prometheus-alerts.yml`.
- **Trazas**: define `OTEL_EXPORTER_OTLP_ENDPOINT` (y si hace falta `OTEL_EXPORTER_OTLP_HEADERS`). Se instrumentan FastAPI, httpx (IA, SUNAT, webhooks) y SQL Server, y cada trabajo es un span `job <tarea>`. En Azure, envíalas a Application Insights con el colector de OpenTelemetry o Azure Monitor. En un VPS, a Grafana Tempo o Jaeger.
- **Logs**: JSON (`INVOICEBOT_LOG_FORMAT=json`) con `job_id`, `task`, `trace_id` y `span_id`.

## Límites

- `INVOICEBOT_API_RATE_PER_MINUTE` (p. ej. 600): peticiones por minuto por clave de API o persona, compartido entre réplicas con Redis. Responde 429 con `Retry-After`.
- `INVOICEBOT_AI_RATE_PER_MINUTE` e `INVOICEBOT_SUNAT_RATE_PER_MINUTE`: llamadas por minuto entre todos los workers.

## Runbooks

### La API no responde

1. `/healthz` responde y `/readyz` no: mira `detail` (base de datos, esquema, cola).
2. Esquema pendiente: ejecuta el Job o servicio `migrate`.
3. SQL Server o Redis caídos: la API responde 503 en `/readyz` y el balanceador deja de enviarle tráfico. Al volver, todo se recupera solo: los trabajos están en SQL Server y el programador republica lo que quedó sin enviar.

### La cola crece

`invoicebot_job_oldest_wait_seconds` alto:

1. ¿Hay workers? `docker compose ps` o las réplicas del Container App. Con KEDA, revisa que la regla `redis` vea la lista.
2. ¿Están lentos? Revisa las trazas de `job documents.process` (OCR o IA) y los límites de llamadas.
3. Escala: `docker compose up -d --scale extractor=4` o sube `workerMaxReplicas`.

### Mensajes muertos

Son fallos de infraestructura (por ejemplo, SQL Server caído al reclamar el trabajo) que agotaron los reintentos de Dramatiq. El trabajo sigue en `jobs` con su estado: `invoicebot jobs list --status queued` y `invoicebot jobs retry <id>`. Limpia la lista `<namespace>:<cola>.XQ` cuando esté resuelto.

### Trabajos fallidos

`invoicebot jobs list --status failed` → `invoicebot jobs show <id>` (error y parámetros) → corrige la causa → `invoicebot jobs retry <id>`.

### Webhooks

`invoicebot webhook list` muestra las entregas fallidas por suscriptor. `invoicebot webhook events` muestra los eventos y el estado de cada entrega. Una entrega fallida no bloquea nada. Cuando el receptor vuelva, publica de nuevo con `invoicebot enqueue webhooks.sweep` (o espera al programador).

## Copias, recuperación y continuidad

| Componente | Copia | RPO | RTO |
| --- | --- | --- | --- |
| Azure SQL | Restauración a un punto en el tiempo (7 a 35 días) y redundancia de zona opcional | ≤ 5 min | < 1 h |
| SQL Server en VPS | `db.backup` diario (`COPY_ONLY, CHECKSUM`) y copia fuera del VPS | 24 h (o menos si se programa más seguido) | < 2 h |
| Redis | AOF; no es fuente de verdad | — | Minutos (el programador republica) |
| Archivos (`/data`) | Azure Files con *soft delete* y copia del volumen en el VPS | 24 h | < 2 h |

**Prueba de restauración (trimestral)**: restaura la última copia en una base nueva (`invoicebot_restore_test`), apunta un contenedor a ella con `INVOICEBOT_DB_NAME` y ejecuta `invoicebot doctor` e `invoicebot status`. Anota el tiempo real: ese es tu RTO.

## Ensayo local con Docker

Ejecuta el [ensayo](../deploy/vps/drill.py) desde la raíz del repositorio con Docker local, Compose 2.24.4 o posterior (para `!override`) y `uv` con las dependencias de desarrollo. Usa SQL Server Developer para pruebas. Identifica con `PREVIOUS_IMAGE` una imagen local de confianza que corresponda a la instalación de partida y que admita la API de trabajos, la carga de documentos y `db init`. Para ensayar la migración 012, elige una imagen con esquema 011.

```bash
docker image inspect "${PREVIOUS_IMAGE:?Define la imagen anterior}" --format '{{.Id}}'
docker pull redis:8
docker pull mcr.microsoft.com/mssql/server:2022-latest
docker build -t invoicebot:candidate .
uv run --locked python -m deploy.vps.drill --previous "$PREVIOUS_IMAGE" --candidate invoicebot:candidate
```

El script imprime los identificadores de las dos imágenes. Crea un proyecto Compose temporal, genera credenciales y publica la API en un puerto libre de `127.0.0.1`. Usa volúmenes propios y un proveedor de IA simulado. Al terminar elimina los contenedores y volúmenes de ese proyecto. Un código de salida distinto de cero indica que el ensayo falló.

1. Carga un XML y un PDF independientes con la imagen anterior. Repite la solicitud con la misma clave de idempotencia y comprueba los originales.
2. Detiene la aplicación, ejecuta la migración y exige una copia previa si se aplican cambios. Repite la migración y verifica que no haya cambios adicionales.
3. Envía 32 comprobantes y comprueba que dos réplicas de entrada y dos de extracción completan trabajos. Comprueba cantidades, importes y contenido binario de los archivos.
4. Con la aplicación detenida, crea una copia SQL y archiva `/data`. Desconecta la base original del ensayo. Restaura la copia en otra base del mismo servidor, ejecuta `DBCC CHECKDB` y recupera los archivos en otro volumen. Arranca con una réplica por cola, verifica los 34 originales y procesa dos documentos nuevos.

El tiempo mostrado va desde el inicio de la restauración hasta la verificación de los originales. Excluye la creación y el traslado de copias. El ensayo utiliza permisos administrativos temporales para la copia SQL. Los permisos del trabajo programado, la recuperación desde otro host, el escalado automático y la continuidad de tráfico requieren pruebas independientes.

**Resultado local del 20 de diciembre de 2026.** Al pasar de la imagen `c49ddc593333` a `99db7a798f46` se aplicó `012_ai_settings` una sola vez. Las cuatro réplicas procesaron trabajo. Con la base de origen fuera de línea, la restauración y comprobación de 34 originales tardó 22,6 s. La instalación recuperada procesó dos comprobantes adicionales.

## Validación por destino

Repite las comprobaciones en un entorno aislado de cada plataforma con la configuración de operación prevista. Usa comprobantes sintéticos y mantén desactivados el buzón y los webhooks de producción.

| Destino | Escalado y actualización | Recuperación en recursos separados |
| --- | --- | --- |
| [VPS](despliegue-vps.md) | Aumenta las réplicas con Compose bajo carga y revisa los identificadores de worker en los trabajos. Aplica la migración y cambia la imagen. | Recupera la copia programada externa, los volúmenes y las carpetas montadas en otro host. |
| [Container Apps](despliegue-azure.md) | Observa las réplicas al crecer y vaciarse la cola. Revisa la ejecución del Job de migración, la revisión activa y la disponibilidad durante el cambio. | Restaura Azure SQL a un punto en el tiempo y recupera Azure Files en un recurso compartido independiente. |
| [Kubernetes](despliegue-kubernetes.md) | Comprueba el reparto de trabajos al escalar los Deployments, la migración de Helm y el estado de los pods durante la actualización. | Restaura SQL y el volumen compartido en una instalación de prueba con sus propios secretos y Redis. |

Registra por destino la fecha, las imágenes y esquemas antes y después, las réplicas activas, los errores de `/readyz` y el último comprobante recuperado. Compara hashes e importes con los originales y procesa una nueva carga. Mide la pérdida de datos y el tiempo total de recuperación frente a los objetivos de la tabla. Guarda las evidencias sin secretos.

## Despliegues sin cortes

- **Container Apps**: cada despliegue crea una revisión nueva. Con `INVOICEBOT_AUTO_MIGRATE=false`, la nueva no queda lista hasta que el Job `migrate` aplica el esquema, y la anterior sigue atendiendo. Para blue/green explícito, usa el modo de varias revisiones con división de tráfico.
- **VPS**: `docker compose pull && docker compose run --rm migrate && docker compose up -d`. Los workers reciben SIGTERM y terminan lo que tienen en curso (hasta 2 minutos). Con dos réplicas de la API tras Caddy no hay corte.

## Seguridad continua

- Dependabot (`.github/dependabot.yml`) para `uv.lock`, la imagen base y las Actions.
- El control obligatorio `docker` de CI bloquea vulnerabilidades `HIGH` y `CRITICAL` con corrección disponible en Trivy. Para reproducirlo ejecuta `trivy image --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 IMAGEN`. Revisa también el informe de avisos sin parche y posibles secretos. Este segundo informe es informativo y omite los valores detectados.
- La imagen de ejecución prescinde de `pip` y `ensurepip`. Actualiza las dependencias en `uv.lock` y vuelve a construir la imagen. CI genera un inventario SPDX. En `main`, el trabajo de publicación compara el identificador de la imagen descargada con el que registró el trabajo de pruebas antes de enviarla a GHCR.
- Lista de verificación (OWASP ASVS nivel 2, resumen):
  - **Autenticación**: SSO con MFA del proveedor, contraseñas con scrypt y bloqueo por intentos.
  - **Sesiones**: cookie `HttpOnly`/`Secure`/`SameSite` con hash en la base, CSRF en cada acción e invalidación al cambiar la contraseña.
  - **Control de acceso**: roles por endpoint y Row-Level Security por empresa.
  - **Validación**: Pydantic en la API, `defusedxml` y límites de tamaño y de archivos.
  - **Criptografía**: TLS hacia SQL Server, Redis con TLS en Azure, HMAC-SHA256 en webhooks y tokens con hash.
  - **Registro**: auditoría con triggers, logs JSON sin secretos y `invoicebot config` que no los muestra.
- Secretos solo en Key Vault (Azure) o en el `.env` del VPS con permisos `600`. Rótalos con `invoicebot apikey revoke` y `invoicebot apikey create`, y con nuevos secretos de webhooks y OIDC.

## Pruebas de carga

`deploy/load/k6-api.js` contra un entorno de pruebas. Referencia de dimensionamiento: 10 000 comprobantes por día por empresa → API con 2 réplicas, `worker` con 1 a 2 y `extractor` con 2 a 4 (según cuántos requieran OCR o IA).
