# Panel de administración

El panel se sirve desde la misma aplicación FastAPI y la misma imagen que la bandeja de revisión. Usa la sesión de la aplicación, sin claves de API en el navegador ni recursos de terceros.

## Primer acceso

1. Prepara SQL Server y aplica las migraciones según la [guía de VPS](despliegue-vps.md) o la [guía de Azure](despliegue-azure.md).
2. Crea una cuenta inicial con `invoicebot user add admin --name "Administrador" --role admin` desde una consola privada. Guarda la contraseña generada en un gestor de contraseñas.
3. Abre `/admin` o pulsa **Administración** en la bandeja de revisión. En desarrollo, con el puerto predeterminado de la CLI, la dirección es `http://127.0.0.1:4317/admin`. En Compose es `http://127.0.0.1:8000/admin` salvo que cambies el puerto publicado.
4. En **Empresas** registra el RUC y la razón social de cada adquirente. La asignación utiliza el RUC del cliente de cada comprobante. En **Usuarios** selecciona el rol y las empresas de cada persona.
5. En **Servicios** comprueba la base de datos, la cola y el proveedor de IA. La comprobación de IA consulta la disponibilidad del modelo. Para medir la extracción, procesa un PDF sin XML.

## Qué muestra cada sección

| Sección | Uso |
| --- | --- |
| Resumen | Filtra por mes de recepción en UTC y empresa. Muestra comprobantes recibidos, pendientes, autorizados para pago y pagados. Incluye actividad diaria, estado de revisión, alertas y tiempos medianos. |
| Revisión | Abre la bandeja de comprobantes con documentos, incidencias y correcciones. Los permisos se aplican en el servidor. |
| Trabajos | Filtra por estado, cancela trabajos que aún no empezaron y reintenta fallidos o cancelados. Las programaciones indican la próxima ejecución. |
| Empresas | Lista de adquirentes y registro de empresas con su condición tributaria. |
| Usuarios | Alta de cuentas locales, edición de rol y alcance por empresa, activación y desactivación. |
| Servicios | Configuración efectiva de integraciones, prueba de conexión de IA y recuento de trabajos activos o terminados en las últimas 24 horas. |

Las cifras de autorización y pago corresponden a los documentos recibidos en el periodo seleccionado. Los trabajos y servicios corresponden a toda la instalación. Si faltan tarifas de IA o mediciones de tiempo, el panel lo indica. La fecha de inicio de un trabajo se presenta en la zona horaria del navegador.

**Subir archivos** acepta hasta 50 comprobantes por envío. Envía cada XML junto con su PDF para que se vinculen. Con Redis, el trabajo de escaneo puede terminar mientras el extractor sigue procesando documentos. Consulta **Trabajos** y actualiza el resumen al finalizar.

## Accesos y operación

- Solo una cuenta con rol `admin` y acceso a todas las empresas puede administrar usuarios. Un cambio de acceso revoca las sesiones de esa cuenta. El panel impide modificar tu propio acceso.
- La contraseña de una nueva cuenta local se presenta una sola vez. Para restablecerla usa `invoicebot user reset-password USUARIO` desde una consola privada. Para SSO, sigue la [guía de identidad y roles](seguridad-y-empresas.md).
- Los cambios y las cargas usan la protección CSRF de la sesión. Los secretos de base de datos, Redis, correo y SUNAT se configuran fuera del navegador.
- Antes de procesar documentos reales, verifica HTTPS, permisos por empresa, retención y restauración de copias, acceso privado a la IA y entregas de correo. Consulta la [guía de operación](operacion.md). Una prueba local no certifica disponibilidad ni cumplimiento tributario.

## Prueba reproducible de Ollama en Windows desde WSL2

Con WSL2 en modo NAT y Ollama escuchando en una interfaz accesible desde WSL, la puerta de enlace suele corresponder al equipo Windows. En modo de red reflejada prueba con `127.0.0.1`. Comprueba la ruta de nuevo si reinicias WSL.

```bash
host_windows=$(ip route show default | awk 'NR==1 {print $3}')
export INVOICEBOT_OLLAMA_URL="http://${host_windows}:11434"
export INVOICEBOT_AI_PROVIDER=ollama
export INVOICEBOT_OLLAMA_MODEL=qwen3.5:4b
curl -fsS "$INVOICEBOT_OLLAMA_URL/api/tags"
INVOICEBOT_TEST_OLLAMA_URL="$INVOICEBOT_OLLAMA_URL" \
  INVOICEBOT_TEST_OLLAMA_MODEL="$INVOICEBOT_OLLAMA_MODEL" \
  uv run pytest tests/integration/test_ollama.py -q
```

La prueba requiere la conexión `INVOICEBOT_TEST_DB_*` a un SQL Server de pruebas con permiso para crear y eliminar su propia base temporal. Genera una factura ficticia en PDF, comprueba los RUC, serie, número, IGV, total y la deduplicación. Sin `INVOICEBOT_TEST_OLLAMA_URL` la suite omite esa prueba. No expongas el puerto 11434 a Internet.
