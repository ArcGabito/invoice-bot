# InvoiceBot · Guía visual del panel web

La bandeja de revisión es la vista de referencia. El usuario puede recorrer comprobantes, comparar importes y consultar el detalle sin perder su posición en la lista. La administración utiliza la misma navegación y combina indicadores de actividad, estado y rendimiento en una cuadrícula que se reorganiza según el ancho disponible.

## Lectura de la referencia

La captura de 1050 × 698 px muestra una barra vertical de unos 52 px, una cabecera de 46 px y una ficha lateral que ocupa aproximadamente el 31 % del ancho. La tabla tiene filas de unos 31 px, una cabecera gris y separadores finos. El contraste más alto corresponde al importe del documento seleccionado. La selección combina un gris ligeramente más claro con una marca de verificación en un círculo de color.

Estas medidas y los tonos de la imagen son estimaciones visuales. Los valores siguientes son los que usa InvoiceBot. La adaptación conserva las proporciones de las tres zonas y aumenta el tamaño de texto y los controles para trabajar con nombres de empresas, RUC e importes largos.

## Color

La paleta se define en [`theme.css`](src/invoicebot/api/static/theme.css). El modo oscuro se mantiene independientemente de la preferencia del sistema. Los campos de fecha y los menús nativos usan `color-scheme: dark`.

| Variable | Color | Uso |
| --- | --- | --- |
| `--bg` | `#0E0E0F` | Fondo de trabajo |
| `--panel` | `#131314` | Tablas, métricas y formularios laterales |
| `--field` | `#1B1B1D` | Entradas, selectores y botones secundarios |
| `--hover` | `#222224` | Fila o control bajo el puntero |
| `--selected` | `#29292C` | Comprobante seleccionado |
| `--line` | `#262628` | Divisiones entre zonas y filas |
| `--edge` | `#343437` | Bordes de botones y menús |
| `--text` | `#F4F4F5` | Texto principal, cantidades e iconos activos |
| `--muted` | `#A4A4AA` | Fechas, etiquetas secundarias y cabeceras de tabla |
| `--accent` | `#C4B5FD` | Foco, enlaces y campos editados |
| `--blue` | `#66ABE0` | Recibidos, en curso e información |
| `--ok` | `#65C59C` | Válido, aprobado o completado |
| `--warning` | `#E5A26B` | Advertencia, pendiente o en cola |
| `--error` | `#F18B91` | Error, rechazo o fallo |

Usa un punto de 7 px junto al texto de cada estado. Mantén las cantidades en blanco cuando la moneda o el signo no indiquen el resultado de una operación. El botón principal usa un fondo blanco suave con texto oscuro. El degradado rosa, lavanda y celeste se reserva para la selección y el pequeño icono de archivo.

## Tipografía

La referencia combina una sans serif de trazo uniforme con cifras monoespaciadas en el detalle. La captura no permite determinar la familia original. InvoiceBot usa [Inter variable](https://fontsource.org/fonts/inter) en su subconjunto latino, distribuida localmente en [WOFF2](src/invoicebot/api/static/fonts/inter-latin.woff2) con [licencia SIL OFL 1.1](src/invoicebot/api/static/fonts/OFL.txt). El navegador puede mostrar `system-ui` y `sans-serif` mientras carga la fuente. Las cifras de las tablas tienen anchura tabular.

| Elemento | Tamaño | Peso | Tratamiento |
| --- | ---: | ---: | --- |
| Título de vista | 19 px | 560 | Espaciado de letras de −0,55 px |
| Título de panel lateral | 17 px | 560 | Separador inferior de 1 px |
| Sección | 14 px | 560 | Mayúscula inicial |
| Cuerpo y tabla | 12,5–13 px | 400–460 | Interlineado de 1,5 |
| Etiqueta y estado | 12 px | 450–500 | Texto breve y legible |
| Importe y cifras principales | 25 px | 650–700 | `--mono`, moneda visible y dos decimales para importes |

## Distribución y formas

| Componente | Implementación |
| --- | --- |
| Navegación | Barra de 90 px con etiquetas visibles, iconos SVG de 18 px y trazo de 1,65. La vista activa se identifica con fondo gris, icono lavanda y `aria-current`. El usuario y la salida quedan al pie. |
| Cabecera | Altura mínima de 56 px. Búsqueda a la izquierda y acciones de la vista a la derecha. |
| Área central | Márgenes de `clamp(18px, 2vw, 32px)`. Separación de 14 a 18 px entre bloques del resumen. Líneas de 1 px delimitan la información. |
| Tabla de revisión | Radio exterior de 11 px y filas de 40 px. Proveedor alineado a la izquierda, importes a la derecha y validación con punto y texto. |
| Detalle | Ancho de `clamp(324px, 31vw, 470px)`. Fecha, proveedor, importe, número de comprobante, adjunto y grupos de campos desplegables. Las incidencias y el historial aparecen bajo la lista junto al identificador seleccionado. |
| Controles | Radio de 7 px, altura mínima de 34 px y separación de 6–10 px. El foco de teclado se distingue con un contorno lavanda. |
| Formularios de administración | Panel lateral derecho de hasta 440 px con fondo atenuado. La carga usa una zona de borde discontinuo. Las acciones se agrupan al final. |

## Interacción y adaptación

- En Administración, `Ctrl K` o `⌘ K` enfoca la búsqueda de secciones. Las flechas recorren los resultados, Intro abre uno y Escape cierra la lista.
- En Revisión, la búsqueda filtra los datos de la bandeja activa. La fila elegida muestra una marca, un fondo diferenciado y un botón con `aria-pressed`. Abrir el adjunto permite cotejar el documento con los campos y volver a la lista.
- Hasta 960 px, los indicadores del resumen pasan debajo de la actividad y el detalle del comprobante aparece debajo de la tabla. Hasta 650 px, el resumen usa una sola columna. Si no hay actividad, muestra una acción para cargar documentos en lugar de ejes vacíos.
- Hasta 760 px, la navegación pasa arriba y muestra etiquetas. Hasta 650 px se distribuye en tres columnas. Los controles principales tienen una altura mínima de 40 px. Hasta 900 px, cada fila administrativa se organiza con etiquetas visibles y las acciones al final. Hasta 580 px, la bandeja presenta el proveedor y el importe sobre el número y el estado.

## Dónde hacer cambios

| Archivo | Responsabilidad |
| --- | --- |
| [`theme.css`](src/invoicebot/api/static/theme.css) | Tipografía, colores, botones, formularios, estados y navegación |
| [`_shell.html`](src/invoicebot/api/templates/_shell.html) | Marca, iconos y navegación según permisos |
| [`admin.css`](src/invoicebot/api/static/admin.css) | Resumen, gráficos, tablas administrativas y formularios laterales |
| [`app.css`](src/invoicebot/api/static/app.css) | Bandeja, ficha, vista previa, acceso, alta inicial, aprobaciones y portal |

A partir de 1180 px de ancho, ajusta el gráfico, las filas y el espaciado del resumen a la altura disponible. En Revisión, mantén visibles las acciones al desplegar los campos y permite desplazar los datos dentro de la ficha. En pantallas de menos de 950 px de alto, los grupos de campos empiezan cerrados.

Para revisar una modificación, comprueba estas ventanas en píxeles CSS.

| Formato | Resoluciones |
| --- | --- |
| 16:9 | 1280×720, 1366×768, 1600×900, 1920×1080, 2560×1440 |
| 16:10 | 1280×800, 1440×900, 1680×1050, 1920×1200, 2560×1600 |
| Otros anchos | 1050 px de referencia y móviles de 390 y 320 px |

Con cinco trabajos recientes, comprueba que el resumen y Servicios caben en las ventanas panorámicas al 100 % de zoom. Redimensiona con una sección desplegada y verifica que puedes acceder a todos los campos y acciones de la ficha. Comprueba el foco con teclado, un nombre de proveedor largo, una búsqueda vacía, un error de formulario y la vista previa de un documento ficticio. Mantén los estilos y las fuentes en el mismo origen para respetar la política de seguridad del panel.
