# Contenedores Linux en Kubernetes

El [chart Helm](../deploy/helm/invoicebot) instala la API con el panel web, un worker general, un extractor y un programador. Antes de instalar o actualizar, un Job de Helm ejecuta `db migrate`. Las réplicas de la aplicación arrancan con las migraciones automáticas desactivadas.

## Preparación

Utiliza un espacio de nombres por instalación. Prepara estos recursos antes de ejecutar Helm.

- Una base de datos SQL Server o Azure SQL ya creada, con acceso para aplicar las migraciones. Prepara copias y recuperación antes de actualizar.
- Redis privado con persistencia, política `noeviction` y un espacio de claves propio.
- Un PVC llamado `invoicebot-data` con acceso `ReadWriteMany`, montable por todos los nodos y escribible por UID 10001. En él se comparten las entradas, las exportaciones y los datos de correo en `/data`.
- Un Secret llamado `invoicebot-runtime` con variables de entorno. Cárgalo desde tu gestor de secretos. Si usas un archivo local protegido, usa `kubectl -n facturas create secret generic invoicebot-runtime --from-env-file=/ruta/privada/runtime.env`. Incluye solo las variables necesarias para los procesos de ejecución.
- Para una base sin usuarios, un Secret independiente llamado `invoicebot-setup` con la clave `INVOICEBOT_BOOTSTRAP_TOKEN`. Sigue la [guía del primer acceso](administracion.md). Solo la API consume este Secret.

Ejemplo de variables para el Secret de ejecución con Ollama privado. Sustituye los valores entre ángulos antes de crear el recurso.

```dotenv
INVOICEBOT_DB_SERVER=sql.interno
INVOICEBOT_DB_NAME=invoicebot
INVOICEBOT_DB_AUTH=sql
INVOICEBOT_DB_USER=invoicebot_app
INVOICEBOT_DB_PASSWORD=<secreto>
INVOICEBOT_REDIS_URL=rediss://:<clave-url-encoded>@redis.interno:6379/0
INVOICEBOT_AI_PROVIDER=ollama
INVOICEBOT_OLLAMA_URL=http://ollama.interno:11434
INVOICEBOT_OLLAMA_MODEL=qwen3.5:4b
INVOICEBOT_PUBLIC_URL=https://facturas.empresa.pe
INVOICEBOT_TIMEZONE=America/Lima
```

## Instalación

Usa la etiqueta de la imagen publicada correspondiente al código. Sustituye la red de ejemplo por las IP o el CIDR del proxy que conecta con la API. Ajusta recursos, réplicas y credenciales del registro en [values.yaml](../deploy/helm/invoicebot/values.yaml) o en tu propio archivo de valores.

```bash
helm lint deploy/helm/invoicebot
helm upgrade --install invoicebot deploy/helm/invoicebot -n facturas \
  --set-string image="ghcr.io/arcgabito/invoice-bot:${IMAGE_TAG:?Define IMAGE_TAG}" \
  --set-string trustedProxies=10.21.0.0/24 \
  --set-string bootstrapSecret=invoicebot-setup --wait --timeout 15m
kubectl -n facturas get deployments,pods,svc
```

El Service interno `invoicebot-api` escucha en el puerto 80 y dirige el tráfico al puerto 8000 del contenedor. Configura un Ingress o Gateway de tu proveedor con HTTPS, redirección desde HTTP y `X-Forwarded-Proto` establecido por el proxy. Limita el acceso al puerto de la API al controlador de entrada y a las sondas del clúster. El chart utiliza `/healthz` y `/readyz` para supervisar la API.

Abre `https://facturas.empresa.pe/admin` y crea el administrador. Después ejecuta de nuevo el comando Helm con `--set-string bootstrapSecret=` y el resto de los valores sin cambios. Cuando la nueva revisión esté lista, elimina el Secret inicial desde tu gestor. Si cambias los secretos de ejecución, reinicia las réplicas para que lean los valores nuevos.

En cada actualización comprueba que la migración sea compatible con la revisión que sigue atendiendo. Volver a una imagen anterior con Helm no revierte la base. Prueba la restauración y la entrega de un XML antes de conectar el buzón real.
