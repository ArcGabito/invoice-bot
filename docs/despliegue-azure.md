# Despliegue en Azure Container Apps

InvoiceBot se despliega con una sola imagen y varios procesos. `deploy/azure/main.bicep` tiene dos modos (`mode`):

**`queue` (por defecto)**: colas en Azure Managed Redis; cada parte escala por separado.

| Recurso | Qué hace | Escala |
| --- | --- | --- |
| Container App `invoicebot-api` | Administración web, API REST, revisión y subida de documentos | Por HTTP (`apiMinReplicas`…3) |
| Container App `invoicebot-worker` | Colas `ingest`, `sunat` y `default` | 0…`workerMaxReplicas` con KEDA según la cola |
| Container App `invoicebot-extractor` | Cola `extract` (OCR e IA, 1 vCPU / 2 GiB) | 0…`workerMaxReplicas` con KEDA, una réplica cada `extractorQueueLength` mensajes |
| Container Apps Job `invoicebot-scheduler` | `invoicebot schedule tick`: tareas programadas y reintentos vencidos | Cron `schedulerCron` (cada 2 min) |
| Container Apps Job `invoicebot-migrate` | `invoicebot db migrate` | Manual, en cada despliegue |
| Azure Managed Redis (`Balanced_B0`) | Colas, límites de llamadas compartidos | TLS (puerto 10000), sin desalojo, AOF, alta disponibilidad |

**`cycle` (clásico, sin Redis)**: un Container Apps Job `invoicebot-cycle` con `invoicebot run` cada 15 minutos y la API. Más barato para pocos documentos.

En los dos modos, el Bicep crea además:

- **Azure SQL Database serverless** (GP_S_Gen5_1, se pausa a los 60 minutos sin uso) con **autenticación solo Microsoft Entra**: la identidad administrada del bot es la administradora del servidor, sin contraseñas que rotar ni guardar.
- **Identidad administrada asignada por el usuario** compartida por todos los procesos (`AZURE_CLIENT_ID` + `INVOICEBOT_DB_AUTH=managed-identity`).
- **Azure Files** montado en `/data` (carpeta de entrada `/data/inbox`, exportaciones `/data/exports`, acceso al correo `/data/app`).
- **Log Analytics**: los logs JSON de todos los contenedores, consultables con KQL.

> Con `mode=queue`, los workers escalan a cero cuando no hay trabajo y el programador corre cada 2 minutos: la base serverless casi no llega a pausarse. Si el volumen es bajo y el costo importa más que la latencia, usa `mode=cycle`.

## Validación sin presupuesto

**Para un presupuesto de cero, realiza las pruebas en Docker con infraestructura propia.** La plantilla de Azure crea servicios facturables. Compilarla localmente permite comprobar la sintaxis sin desplegar recursos.

| Prueba | Verificación sin contratar recursos | Límite |
| --- | --- | --- |
| Escalado, actualización y copias | [Ensayo Docker](operacion.md#ensayo-local-con-docker) con SQL Server Developer, Redis y archivos ficticios | No mide el escalado gestionado ni la restauración del proveedor |
| Infraestructura | `docker compose config --quiet`, `helm lint deploy/helm/invoicebot`, `helm template invoicebot deploy/helm/invoicebot` y `az bicep build --file deploy/azure/main.bicep --stdout` | No ejercita permisos de Azure ni redes reales |
| IA | Ollama local y pruebas de contrato HTTP de Foundry | La identidad administrada y sus roles requieren recursos reales |
| Impuestos y ERP | Datos sintéticos, respuestas SIRE simuladas, CRE de muestra y lectura del XLSX generado | La aceptación de archivos reales depende de cada importador |

### Alcance de las ofertas de Azure

- [Container Apps Consumption](https://azure.microsoft.com/en-us/pricing/details/container-apps/) incluye por suscripción y mes 180 000 vCPU-s, 360 000 GiB-s y dos millones de solicitudes. Con 0,5 vCPU y 1 GiB equivalen a 100 horas de una réplica activa si ningún otro proceso consume la cuota. La API arranca con `apiMinReplicas=1`. Reducir el mínimo a cero y usar `mode=cycle` evita Redis, pero quedan otras fuentes de consumo.
- [Azure SQL Database gratis](https://learn.microsoft.com/en-us/azure/azure-sql/database/free-offer?view=azuresql) requiere crear una base acogida expresamente a la oferta. Incluye al mes 100 000 segundos de núcleo virtual y 32 GB tanto para datos como para copias. Elige la pausa al agotar la cuota. La base serverless del Bicep no activa esta oferta. Las restricciones de restauración impiden dar por validada la recuperación de producción.
- [Azure Files](https://azure.microsoft.com/en-us/pricing/details/storage/files/), [Managed Redis](https://azure.microsoft.com/en-us/pricing/details/managed-redis/), los registros y la [inferencia en Foundry](https://azure.microsoft.com/en-us/pricing/details/microsoft-foundry/) pueden generar costes adicionales. En [AKS](https://azure.microsoft.com/en-us/pricing/details/kubernetes-service/) el nivel gratuito cubre la administración del clúster y se facturan los nodos.

Para cerrar las pruebas pendientes, usa un entorno de ensayo ya autorizado con créditos o capacidad disponible y revisa sus límites antes de desplegar. Una alerta presupuestaria por sí sola no impone un tope de gasto.

## Requisitos

- Una suscripción de Azure y la CLI (`az login`).
- La imagen publicada: el workflow **CI** la publica en `ghcr.io/arcgabito/invoice-bot` en cada push a `main`. Haz el paquete **público** en GitHub (Packages → invoice-bot → Package settings → Change visibility) o pasa `registryServer`, `registryUsername` y `registryPassword` (un token con `read:packages`).

## Desplegar

Para una instalación nueva genera un código de alta con `openssl rand -hex 32` y guárdalo en un gestor de secretos. Facilita ese valor mediante la variable `INVOICEBOT_BOOTSTRAP_TOKEN` al ejecutar el despliegue. En una actualización normal omite el parámetro `bootstrapToken`.

```bash
az group create -n rg-invoicebot -l eastus2
az deployment group create -g rg-invoicebot \
  -f deploy/azure/main.bicep -p deploy/azure/main.parameters.json \
  -p aiProvider=azure aiEndpoint="$INVOICEBOT_AZURE_ENDPOINT" aiModel="$INVOICEBOT_AZURE_MODEL" bootstrapToken="$INVOICEBOT_BOOTSTRAP_TOKEN"
az containerapp job start -g rg-invoicebot -n invoicebot-migrate   # crea el esquema
```

La salida muestra `apiUrl` (HTTPS con certificado administrado). Las réplicas no migran el esquema (`INVOICEBOT_AUTO_MIGRATE=false`): mientras falte, `/readyz` responde 503 y la revisión anterior sigue atendiendo.

Espera a que el Job termine con estado `Succeeded`. La salida `adminUrl` abre el [panel](administracion.md) por HTTPS. En el primer acceso registra el administrador con el código. Bicep pasa este secreto solo a la API. Retíralo al terminar y vuelve a desplegar sin el parámetro. Para un dominio propio establece `publicUrl` con su URL HTTPS para los enlaces de aprobación y del portal.

## Azure AI Foundry

Usa el nombre del despliegue en `aiModel` y la URL HTTPS de tu recurso en `aiEndpoint`. Si dejas `aiApiKey` vacío, concede a la identidad administrada de InvoiceBot acceso de inferencia al recurso. El despliegue del bot no crea el modelo ni asigna permisos en Foundry. Como alternativa, usa una API key desde [Servicios → Configurar IA](administracion.md#configurar-la-ia). Para el cifrado de las claves guardadas en SQL puedes inyectar `aiSettingsKey` desde tu gestor de secretos.

### Verificar la identidad administrada

1. En un entorno de pruebas, elige un despliegue de Azure OpenAI que admita [salidas estructuradas en Chat Completions v1](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/structured-outputs). InvoiceBot solicita el ámbito `https://ai.azure.com/.default`.
2. Comprueba que la identidad de la API y del extractor (por defecto, `invoicebot-id`) tenga acceso al recurso del modelo. Para Azure OpenAI, consulta el rol [Cognitive Services OpenAI User](https://learn.microsoft.com/en-us/azure/foundry-classic/openai/how-to/managed-identity). Confirma que `AZURE_CLIENT_ID` corresponde a esa identidad y que ambas aplicaciones tienen conectividad al endpoint.
3. En **Servicios → Configurar IA**, selecciona Azure AI Foundry, el endpoint, el nombre del despliegue y la identidad administrada. Guarda los cambios. Cada prueba de inferencia puede generar un cargo.
4. Abre una [consola de la réplica](https://learn.microsoft.com/en-gb/azure/container-apps/container-console) con los nombres reales del grupo y la aplicación.

```bash
az containerapp exec --resource-group rg-invoicebot --name invoicebot-api --command /bin/sh
```

Dentro del contenedor ejecuta la comprobación sin `--provider` para utilizar la misma configuración que el panel.

```bash
invoicebot --json verify-ai --require-azure-identity
```

Exige código de salida cero, `ok=true`, `provider=azure`, `auth=managed_identity`, el despliegue previsto en `model` y ocho entradas en `fields`. El comando rechaza una API key antes de enviar la muestra. Para probar exclusivamente las variables de entorno, usa `invoicebot --json --provider azure verify-ai --require-azure-identity`. Esa variante omite la configuración de SQL.

Finalmente, sube un PDF sintético sin XML, comprueba en **Trabajos** que el extractor lo procesó y revisa los datos de la factura. Registra la revisión, la fecha y la duración junto a la [evidencia operativa](operacion.md#validación-por-destino). Omite credenciales, tokens y documentos de clientes.

## Ollama desde Azure

Para un servidor de inferencia privado, configura conectividad y DNS entre el entorno de Container Apps y el servidor. En un entorno nuevo puedes indicar la subred de infraestructura preparada para Container Apps. La plantilla no crea la VPN, el servidor de IA ni los registros DNS.

```bash
az deployment group create -g rg-invoicebot \
  -f deploy/azure/main.bicep -p deploy/azure/main.parameters.json \
  -p image="ghcr.io/arcgabito/invoice-bot:$IMAGE_TAG" \
  -p bootstrapToken="$INVOICEBOT_BOOTSTRAP_TOKEN" aiProvider=ollama ollamaUrl="$INVOICEBOT_OLLAMA_URL" ollamaModel=qwen3.5:4b \
  -p infrastructureSubnetId="$INVOICEBOT_INFRASTRUCTURE_SUBNET_ID"
```

Usa una imagen publicada que contenga el panel. Ejecuta el Job de migraciones y prueba la carga de un PDF sintético en **Administración → Servicios** y **Subir archivos**. Para GitHub Actions, selecciona `ollama` en `ai_provider` y define las variables de entorno de GitHub `INVOICEBOT_OLLAMA_URL` y, cuando corresponda, `INVOICEBOT_INFRASTRUCTURE_SUBNET_ID` e `INVOICEBOT_PUBLIC_URL`.

## Configuración

Las variables de `.env.example` se pasan en `extraEnv` (no secretas) y `extraSecrets` (secretas: se guardan como secretos de Container Apps):

```bash
az deployment group create -g rg-invoicebot -f deploy/azure/main.bicep \
  -p deploy/azure/main.parameters.json \
  -p aiProvider=azure aiEndpoint="$INVOICEBOT_AZURE_ENDPOINT" aiModel="$INVOICEBOT_AZURE_MODEL" \
  -p extraSecrets='{"INVOICEBOT_MAIL_MS_CLIENT_SECRET":"…","INVOICEBOT_SUNAT_CLIENT_SECRET":"…"}' \
  -p extraEnv='[{"name":"INVOICEBOT_MAIL_PROVIDER","value":"graph"},{"name":"INVOICEBOT_MAIL_USER","value":"facturas@empresa.pe"},{"name":"INVOICEBOT_MAIL_MS_TENANT","value":"<id-del-directorio>"},{"name":"INVOICEBOT_MAIL_MS_CLIENT_ID","value":"<id-de-la-app>"}]'
```

- **Programación**: `INVOICEBOT_SCHEDULE_*` en `extraEnv` (cron en la zona de la empresa). El Job `scheduler` solo encola: lo pesado lo hacen los workers.
- **Límites de llamadas**: `INVOICEBOT_AI_RATE_PER_MINUTE` e `INVOICEBOT_SUNAT_RATE_PER_MINUTE` se respetan entre todas las réplicas (el contador está en Redis).
- **Redis propio**: `deployRedis=false` y `redisUrl=rediss://:clave@host:puerto/0`. Los workers quedan con una réplica mínima (las reglas de KEDA se generan solo con Azure Managed Redis).
- **Correo de Microsoft 365**: usa el permiso de aplicación limitado al buzón de facturas (ver [correo-empresa.md](correo-empresa.md)).
- **Carpeta de entrada**: además del correo y de `POST /api/v1/documents`, puedes subir archivos al recurso compartido de Azure Files (`inbox/`), por ejemplo con Azure Storage Explorer o AzCopy.
- **Exportaciones**: con `INVOICEBOT_RUN_EXPORT=xlsx`, la tarea `exports.monthly` deja `exports/invoices-AAAA-MM.xlsx` en Azure Files; también se descargan desde la API (`GET /api/v1/exports`).
- **Copias de seguridad**: Azure SQL las hace solo (restauración a un punto en el tiempo); `db.backup` informa que no aplica.

## Usar un SQL Server existente

Con `deploySql=false` y `existingSqlServer=servidor.database.windows.net`, da acceso a la identidad en la base:

```sql
CREATE USER [invoicebot-id] FROM EXTERNAL PROVIDER;
ALTER ROLE db_owner ADD MEMBER [invoicebot-id];
```

Para un SQL Server con usuario y contraseña, pasa `INVOICEBOT_DB_AUTH=sql` e `INVOICEBOT_DB_USER` en `extraEnv` e `INVOICEBOT_DB_PASSWORD` en `extraSecrets`.

## Despliegue desde GitHub Actions

`.github/workflows/deploy-azure.yml` (manual, *Run workflow*) despliega el Bicep y luego ejecuta el Job `migrate` y espera a que termine. Usa una federación OIDC: crea una aplicación en Entra con una credencial federada para `repo:ArcGabito/invoice-bot:environment:production`, dale el rol *Contributor* en el grupo de recursos y guarda `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` y `AZURE_SUBSCRIPTION_ID` como secretos del entorno `production`. Para Azure AI Foundry y Chat Completions usa las variables `INVOICEBOT_AI_ENDPOINT` e `INVOICEBOT_AI_MODEL`. Para autorizar destinos privados adicionales, configura la variable de entorno de GitHub `INVOICEBOT_AI_ALLOWED_ORIGINS` (parámetro Bicep `aiAllowedOrigins`). Según el proveedor, el secreto opcional es `INVOICEBOT_AZURE_API_KEY`, `INVOICEBOT_COMPATIBLE_API_KEY` o `INVOICEBOT_OLLAMA_API_KEY`. El secreto `INVOICEBOT_AI_SETTINGS_KEY` debe ser estable y compartido entre réplicas. Para el alta inicial añade el secreto `INVOICEBOT_BOOTSTRAP_TOKEN` al entorno de producción. Retíralo tras crear el administrador y vuelve a ejecutar el despliegue.

## Operación

```bash
# Réplicas de cada worker (suben con la cola y bajan a 0 sin trabajo)
az containerapp replica list -g rg-invoicebot -n invoicebot-extractor -o table
# Últimas ejecuciones del programador
az containerapp job execution list -g rg-invoicebot -n invoicebot-scheduler -o table
```

Desde la API (con una clave de API): `GET /api/v1/jobs?status=failed`, `POST /api/v1/jobs/{id}/retry`, `GET /api/v1/schedules` y `GET /metrics` (Prometheus).

Errores en Log Analytics:

```kusto
ContainerAppConsoleLogs_CL
| where ContainerAppName_s startswith "invoicebot"
| extend log = parse_json(Log_s)
| where log.level in ("warning", "error")
| project TimeGenerated, ContainerAppName_s, log.msg, log.error, log.job_id, log.task
| order by TimeGenerated desc
```
