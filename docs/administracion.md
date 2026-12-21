# Panel de administración

El panel se sirve desde la misma aplicación FastAPI y la misma imagen que la bandeja de revisión. Usa la sesión de la aplicación, sin claves de API en el navegador ni recursos de terceros.

## Primer acceso

1. Prepara el despliegue en [VPS](despliegue-vps.md), [Azure](despliegue-azure.md) o [Kubernetes](despliegue-kubernetes.md). Genera un código aleatorio con `openssl rand -hex 32`, guárdalo en un gestor de secretos y proporciona el mismo valor a las réplicas de la API en `INVOICEBOT_BOOTSTRAP_TOKEN`. Aplica las migraciones.
2. Abre `https://tu-dominio/admin`. En una base sin usuarios, el asistente `/setup` solicita el código, un usuario y una contraseña de al menos 12 caracteres. El proxy debe transmitir `X-Forwarded-Proto: https` y estar entre los proxies de confianza. La API rechaza el alta inicial por HTTP.
3. Inicia sesión y retira el código del despliegue. El asistente se deshabilita cuando existe cualquier usuario, incluso inactivo, o cuando falta el código. Para recuperar la única cuenta desactivada usa la consola de mantenimiento y revisa los permisos antes de reactivarla.
4. En **Empresas** registra el RUC y la razón social de cada adquirente. La asignación utiliza el RUC del cliente de cada comprobante. En **Usuarios** selecciona el rol y las empresas de cada persona.
5. En **Servicios** comprueba la base de datos, la cola y el proveedor de IA. La comprobación de IA consulta el modelo en Ollama o envía un mensaje breve al despliegue remoto. Usa **Validar extracción** para probar el modelo activo con una factura ficticia.

## Qué muestra cada sección

| Sección | Uso |
| --- | --- |
| Resumen | Filtra por mes de recepción en UTC y empresa. Muestra comprobantes recibidos, pendientes, autorizados para pago y pagados. Incluye actividad diaria, estado de revisión, alertas y tiempos medianos. |
| Revisión | Abre la bandeja de comprobantes con documentos, incidencias y correcciones. Los permisos se aplican en el servidor. |
| Trabajos | Filtra por estado, cancela trabajos que aún no empezaron y reintenta fallidos o cancelados. Edita los horarios existentes, pausa o reactiva una tarea y consulta su próxima ejecución. |
| Empresas | Busca por razón social o RUC y registra empresas con su condición tributaria. |
| Usuarios | Busca por nombre, usuario o rol. Crea cuentas locales y edita permisos por empresa. |
| Servicios | Configuración de proveedor, endpoint, modelo y autenticación de IA, prueba de conexión, validación de extracción y recuento de trabajos activos o terminados en las últimas 24 horas. |

Las cifras de autorización y pago corresponden a los documentos recibidos en el periodo seleccionado. Los trabajos y servicios corresponden a toda la instalación. Si faltan tarifas de IA o mediciones de tiempo, el panel lo indica. La fecha de inicio de un trabajo se presenta en la zona horaria del navegador.

En **Revisión**, selecciona un comprobante para ver sus incidencias e historial bajo la lista. Abre el archivo adjunto para cotejar los datos. Los campos editables se agrupan en datos del comprobante, emisor y cliente, importes e impuestos y detracción. Las secciones con cambios muestran **Editado** hasta que guardes las correcciones.

**Subir archivos** acepta hasta 50 comprobantes por envío. Envía cada XML junto con su PDF para que se vinculen. Con Redis, el trabajo de escaneo puede terminar mientras el extractor sigue procesando documentos. Consulta **Trabajos** y actualiza el resumen al finalizar.

## Accesos y operación

- Solo una cuenta con rol `admin` y acceso a todas las empresas puede administrar usuarios. Un cambio de acceso revoca las sesiones de esa cuenta. El panel impide modificar tu propio acceso.
- La contraseña de una nueva cuenta local se presenta una sola vez. En **Usuarios → Restablecer contraseña** puedes generar una nueva para otra cuenta local activa. La operación cierra todas sus sesiones. Para SSO, sigue la [guía de identidad y roles](seguridad-y-empresas.md).
- Los cambios y las cargas usan la protección CSRF de la sesión. Los secretos de base de datos, Redis, correo y SUNAT se configuran fuera del navegador.
- Antes de procesar documentos reales, verifica HTTPS, permisos por empresa, retención y restauración de copias, acceso privado a la IA y entregas de correo. Consulta la [guía de operación](operacion.md). Una prueba local no certifica disponibilidad ni cumplimiento tributario.

## Programaciones

El programador registra las tareas configuradas en su primera ejecución. En **Trabajos → Tareas programadas → Editar** elige una frecuencia habitual o una expresión cron de cinco campos. El horario se interpreta en `INVOICEBOT_TIMEZONE`. La siguiente ejecución se muestra en esa misma zona. La pausa evita nuevas ejecuciones y conserva el historial y los parámetros de la tarea. Los trabajos ya encolados se gestionan por separado.

Al guardar, el horario pasa a ser manual en SQL y tiene prioridad sobre `INVOICEBOT_SCHEDULE_*`, incluso tras reiniciar. El programador debe seguir activo para ejecutarlo. En Azure elige el modo `queue`. El modo `cycle` sigue el horario del Job de Azure.

## Configurar la IA

Abre `/admin#servicios` con una sesión de administración global y pulsa **Configurar IA**. Es una única configuración para todas las empresas. Los trabajos nuevos leen la configuración desde SQL, incluso en otras réplicas. Un trabajo en curso conserva el proveedor con el que empezó. El argumento explícito `--provider` de la CLI usa los valores del entorno para esa ejecución.

| Proveedor | URL base de ejemplo | Modelo | Autenticación |
| --- | --- | --- | --- |
| Ollama | `http://ollama:11434` | `qwen3.5:4b` | Sin clave en la red privada o Bearer con HTTPS |
| Azure AI Foundry | `https://recurso.services.ai.azure.com/openai/v1` | Nombre de despliegue | API key o identidad administrada |
| Chat Completions | `https://ia.empresa.pe/v1` | Identificador del modelo | Bearer con HTTPS o sin clave en un servicio de confianza |

1. Indica el proveedor, endpoint y modelo. Para Foundry se admiten también los recursos `*.openai.azure.com`. Usa un [despliegue compatible con Chat Completions v1](https://learn.microsoft.com/en-us/azure/foundry/openai/latest) y salida estructurada `json_schema`. El proveedor compatible utiliza el mismo formato. InvoiceBot valida la respuesta con Pydantic. Tesseract procesa las imágenes en Linux y solo se envía el texto al proveedor.
2. Pulsa **Probar sin guardar**. Ollama consulta el catálogo de modelos. Los proveedores remotos reciben una consulta breve sin facturas que puede generar un cargo.
3. **Guardar cambios** activa el destino para los trabajos siguientes. La configuración del panel prevalece sobre el entorno. Si otro administrador cambió la versión mientras editabas, actualiza la vista antes de guardar.
4. Pulsa **Validar extracción** y confirma el envío. La API envía al modelo activo el texto fijo de una factura ficticia, lo que puede generar un cargo. Comprueba el esquema y ocho campos (es comprobante, RUC del emisor y del cliente, serie, número, moneda, total e IGV). Muestra el modelo, el método de autenticación y la duración. InvoiceBot no guarda la factura ni la respuesta en la bandeja.
5. Para incluir la lectura del archivo y las colas, sube un PDF sintético sin XML asociado en el entorno de pruebas y comprueba el resultado en la bandeja.

### Destinos y claves

- Para Ollama y servicios compatibles se admiten los endpoints de despliegue, el servicio interno `http://ollama:11434` y, en modo compatible, `https://api.openai.com`. Autoriza otros orígenes de confianza con `INVOICEBOT_AI_ALLOWED_ORIGINS`, separados por comas, en la API y los workers. Incluye el protocolo y el puerto, sin ruta. Esta restricción limita las peticiones desde el panel a la red interna del servidor.
- Introduce las API keys en el campo protegido y usa HTTPS. La clave guardada no se muestra. Dejar el campo vacío conserva la clave únicamente para el mismo proveedor y endpoint. Cambiar a un modo sin clave elimina la copia guardada en SQL.
- Para cifrar en producción, proporciona la misma clave Fernet `INVOICEBOT_AI_SETTINGS_KEY` a todas las réplicas desde el gestor de secretos. Puedes generarla con `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Si la omites se crea `.ai-settings.key` en `INVOICEBOT_DATA_DIR` al guardar la primera API key. Mantén ese directorio privado y persistente, compartido por API y workers. Respalda la clave por separado. Si cambias de clave maestra, retira antes la credencial guardada desde el panel y vuelve a introducirla tras el cambio.
- Sin cambios en el panel, los valores provienen de `.env.example`. Para Azure, omitir la API key activa la identidad administrada. Asigna a esa identidad acceso de inferencia y define `AZURE_CLIENT_ID` si es una identidad asignada por el usuario.

## Prueba de Ollama

Usa el proveedor Ollama para su API nativa. Si necesitas pasar por una pasarela Chat Completions hacia `qwen3.5:4b`, configura `INVOICEBOT_COMPATIBLE_REASONING_EFFORT=none` en la API y los workers para desactivar el razonamiento. En la prueba con el modelo local se evitó así un tiempo de espera de 120 segundos. Deja la variable vacía si tu servicio no admite ese parámetro. Este ajuste no afecta a Foundry.

Usa un equipo Linux con acceso autorizado al servicio privado de inferencia. En Compose puedes comprobar el modelo con `docker compose exec ollama ollama list` y desde **Servicios → Comprobar conexión de IA**.

```bash
export INVOICEBOT_OLLAMA_URL=http://ollama.red-interna:11434
export INVOICEBOT_AI_PROVIDER=ollama
export INVOICEBOT_OLLAMA_MODEL=qwen3.5:4b
curl -fsS "$INVOICEBOT_OLLAMA_URL/api/tags"
INVOICEBOT_TEST_OLLAMA_URL="$INVOICEBOT_OLLAMA_URL" \
  INVOICEBOT_TEST_OLLAMA_MODEL="$INVOICEBOT_OLLAMA_MODEL" \
  uv run pytest tests/integration/test_ollama.py -q
```

La prueba requiere la conexión `INVOICEBOT_TEST_DB_*` a un SQL Server de pruebas con permiso para crear y eliminar su propia base temporal. Genera una factura ficticia en PDF, comprueba los RUC, serie, número, IGV, total y la deduplicación. Sin `INVOICEBOT_TEST_OLLAMA_URL` la suite omite esa prueba. No expongas el puerto 11434 a Internet.
