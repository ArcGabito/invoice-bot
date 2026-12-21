# Seguridad de InvoiceBot

**[Reportar una vulnerabilidad en privado](https://github.com/ArcGabito/invoice-bot/security/advisories/new)**

Inicia sesión en GitHub y usa el formulario privado del repositorio. También puedes acceder desde **Security → Advisories → Report a vulnerability**. Si el formulario no aparece, consulta la [guía de GitHub para reportes privados](https://docs.github.com/es/code-security/how-tos/report-and-fix-vulnerabilities/report-a-vulnerability/privately-reporting-a-security-vulnerability).

Evita abrir una incidencia, discusión o solicitud de cambios pública con detalles de una vulnerabilidad. Si el problema afecta a una instalación empresarial en uso, avisa también al equipo de seguridad de la organización por su canal interno.

## Qué reportar

Usa el canal privado si un fallo puede comprometer la confidencialidad, integridad o disponibilidad de InvoiceBot. Algunos casos relevantes son el acceso a comprobantes de otra empresa, una aprobación sin permisos, la exposición de credenciales, el envío de datos a un destino de IA no autorizado o el procesamiento inseguro de adjuntos.

Para errores funcionales sin impacto en la seguridad, sigue la [guía de contribución](CONTRIBUTING.md).

## Qué incluir en el reporte

| Campo | Información útil |
| --- | --- |
| Versión | Commit, etiqueta o digest exacto de la imagen y fecha de la prueba |
| Entorno | Compose, Azure Container Apps o Kubernetes, componentes afectados y configuración relevante anonimizada |
| Condiciones previas | Rol, permisos y alcance por empresa necesarios para observar el problema |
| Reproducción | Pasos mínimos en una instalación aislada y autorizada, con datos ficticios |
| Impacto | Resultado esperado, resultado observado y qué información u operaciones quedan expuestas |
| Evidencia | Fragmentos de registros o capturas depuradas y posibles mitigaciones, si las conoces |

Limita las pruebas a sistemas propios o con autorización expresa. Si encuentras datos de terceros, detén la prueba y describe lo observado sin copiar esos datos.

**Incluso en un reporte privado**, sustituye los valores sensibles por ejemplos ficticios. Excluye documentos originales, RUC o DNI reales, datos bancarios, correos, volcados SQL, archivos de entorno, cookies, claves, enlaces de aprobación y enlaces de acceso al portal. Revisa también las cabeceras HTTP y las respuestas del modelo de IA.

## Versiones y seguimiento

La referencia para comprobar una corrección es la rama [`main`](https://github.com/ArcGabito/invoice-bot/tree/main). El flujo de publicación etiqueta la imagen con el SHA del commit y con `latest`. Para identificar una instalación que use `latest`, conserva el digest de la imagen desplegada. El proyecto no ha definido un calendario de soporte para ramas antiguas ni plazos garantizados de respuesta.

Mantén la conversación y las evidencias en el reporte privado. Coordina con los mantenedores la publicación de detalles para dar tiempo a preparar y verificar una corrección. Consulta los [avisos de seguridad de InvoiceBot](https://github.com/ArcGabito/invoice-bot/security/advisories) y el [registro de cambios](CHANGELOG.md) antes de actualizar.

## Si se ha expuesto una credencial

1. Avisa al responsable de la instalación y revoca o rota la credencial en el servicio que la emitió. Eliminar el archivo o comentario donde apareció no invalida la credencial.
2. Actualiza los secretos de las réplicas afectadas y verifica que el acceso anterior ya no funciona. Si se expuso la clave maestra de IA, revisa también las credenciales cifradas con ella. Consulta la [guía de claves y destinos](docs/administracion.md#destinos-y-claves) antes de cambiarla.
3. Revisa la auditoría y los accesos durante el periodo de exposición. Conserva la evidencia en un lugar restringido. Si el origen fue un fallo del producto, comunícalo por el formulario privado.

## Referencias para operar el servicio

- [Administración](docs/administracion.md) explica el alta inicial por HTTPS, la retirada del secreto de instalación y la configuración de IA compartida entre empresas.
- [Empresas, roles y auditoría](docs/seguridad-y-empresas.md) describe el aislamiento de datos, los permisos y el inicio de sesión único.
- [Operación](docs/operacion.md) cubre la recuperación, las copias y los controles de la imagen. El control de Trivy en CI bloquea hallazgos altos o críticos con corrección disponible. Revisa también el informe de hallazgos sin parche antes de desplegar.
