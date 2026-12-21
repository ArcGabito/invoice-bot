# Contribuir a InvoiceBot

InvoiceBot procesa comprobantes y cuentas por pagar para empresas peruanas. El proyecto se ejecuta en Linux. Consulta el [README](README.md) para conocer la arquitectura y el [plan de trabajo](ROADMAP.md) para ver las funciones pendientes.

## Elegir el canal

- Para un error funcional, abre una [incidencia](https://github.com/ArcGabito/invoice-bot/issues/new) con la versión o el commit, el entorno, los pasos para reproducirlo y el resultado esperado y observado. Usa documentos ficticios.
- Para una función nueva, describe el proceso de negocio y cómo se comprobará el resultado. Si afecta a una regla tributaria, incluye la fuente oficial y su fecha de vigencia.
- Para un posible problema de seguridad, sigue [SECURITY.md](SECURITY.md) antes de publicar detalles, pruebas o cambios de código.

## Preparar el entorno en Linux

Usa Git y `uv`. El archivo [`.python-version`](.python-version) selecciona Python 3.13. Para las integraciones instala unixODBC y Microsoft ODBC Driver 18 for SQL Server. Para probar el OCR instala Tesseract y los idiomas español e inglés.

Si no tienes permiso de escritura, crea un fork y sustituye la URL del ejemplo por la de tu copia.

```bash
git clone https://github.com/ArcGabito/invoice-bot.git
cd invoice-bot
git switch -c fix/validacion-importes
uv sync --locked
uv run pytest -q tests/unit
```

Las pruebas unitarias usan datos sintéticos y pueden ejecutarse sin un servidor SQL ni una cuenta de IA. Para levantar el conjunto completo, sigue la [guía de Docker Compose](docs/despliegue-vps.md) con una imagen local y credenciales exclusivas de desarrollo.

## Elegir dónde hacer el cambio

| Si modificas… | Empieza por… | Comprueba también… |
| --- | --- | --- |
| Reglas de facturación o impuestos | `src/invoicebot/domain/` | Redondeos, fechas límite y casos inválidos en `tests/unit/` |
| Procesamiento y trabajos | `src/invoicebot/application/` | Reintentos, duplicados y efectos de ejecutar dos veces el mismo trabajo |
| SQL, OCR o proveedores de IA | `src/invoicebot/infrastructure/` | Integración con servicios de prueba y tratamiento de errores |
| Panel web o API | `src/invoicebot/api/` | Permisos, aislamiento entre empresas y protección CSRF |
| Contenedores o despliegue | `Dockerfile`, `docker-compose.yml` y `deploy/` | Plantillas de Azure y Kubernetes, migración y recuperación |

Usa [los generadores de pruebas](tests/builders.py) para crear comprobantes ficticios. Para corregir un error, añade una prueba que falle antes del cambio y pase después. Si cambia el esquema SQL, agrega una migración numerada y prueba tanto una instalación vacía como la actualización desde la versión anterior. Conserva las migraciones ya publicadas.

## Ejecutar las pruebas de integración

Usa servicios **desechables y aislados de producción**. Cada sesión de pytest crea y elimina una base `invoicebot_test_<id>`. La cuenta de pruebas necesita permisos para esas operaciones. La configuración SQL se lee del entorno o de `.env.test`. Las variables de entorno tienen prioridad para cada nombre.

Ejemplo de `.env.test` para un SQL Server local con certificado autofirmado. Sustituye los valores de ejemplo por los del servidor de pruebas.

```dotenv
INVOICEBOT_TEST_DB_SERVER=127.0.0.1
INVOICEBOT_TEST_DB_PORT=1433
INVOICEBOT_TEST_DB_USER=usuario_de_pruebas
INVOICEBOT_TEST_DB_PASSWORD=<contraseña-de-pruebas>
INVOICEBOT_TEST_DB_TRUST_CERT=true
```

También puedes definir `INVOICEBOT_TEST_DB_CONNECTION_STRING` en lugar de los campos separados. Para comprobar las colas, exporta en la terminal la URL de una instancia de Redis dedicada a pruebas. Los indicadores `REQUIRED` hacen que la ejecución falle si falta algún servicio.

```bash
export INVOICEBOT_TEST_DB_REQUIRED=true
export INVOICEBOT_TEST_REDIS_REQUIRED=true
export INVOICEBOT_TEST_REDIS_URL=redis://127.0.0.1:6379/15
uv run pytest -ra --cov --cov-report=term-missing:skip-covered
```

Para la prueba opcional de [extracción con Ollama](tests/integration/test_ollama.py), mantén disponible SQL Server y usa un modelo ya instalado. Esta prueba procesa un PDF ficticio y comprueba los importes y la detección de duplicados.

```bash
INVOICEBOT_TEST_OLLAMA_URL=http://127.0.0.1:11434 \
INVOICEBOT_TEST_OLLAMA_MODEL=qwen3.5:4b \
uv run pytest -q tests/integration/test_ollama.py
```

## Preparar el pull request

```bash
uv lock --check
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy
git diff --check
```

1. Mantén el cambio centrado en un objetivo. Actualiza la documentación y `.env.example` cuando cambie la configuración. Si cambian las dependencias, genera `uv.lock` con `uv` e inclúyelo en el mismo PR.
2. Revisa `git diff --cached` antes del commit. Excluye archivos de entorno locales, claves, mensajes de correo, comprobantes reales, exportaciones y copias de SQL. Comprueba también las capturas de pantalla.
3. Sube la rama con `git push -u origin HEAD` y abre un PR hacia `ArcGabito/invoice-bot:main`. Explica el problema, el cambio, las pruebas ejecutadas y las omitidas. Para cambios operativos incluye los pasos de actualización y recuperación.
4. La rama `main` está protegida. El [flujo de CI](.github/workflows/ci.yml) exige que pasen `lint`, `test`, `cloud` y `docker`. Si falla un control, revisa sus registros y corrige la causa en la misma rama.

Las contribuciones se distribuyen bajo la [licencia MIT del proyecto](LICENSE.md).
