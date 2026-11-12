# Qwen Local

Editor local para Windows, PySide6 y Ollama. Modelo fijo `qwen3.5:9b`, sin voz, cuentas, cloud, terminal del modelo ni frameworks de agentes.

## Instalar la aplicación

Ejecuta `QwenLocal-Setup-0.2.5.exe`. El asistente permite elegir la carpeta de instalación; propone `E:\QwenLocal` cuando existe ese disco. Python y PySide6 van incluidos.

El segundo paso puede copiar **OllamaRuntime** y **models** desde una copia local existente, por ejemplo `E:\QwenCodex`. La copia es opcional y ocupa aproximadamente 9 GB en este equipo. No se descargan modelos durante el asistente ni se copian chats o repositorios del origen. Con ese motor junto a la app, Qwen Local inicia Ollama automáticamente en localhost cuando hace falta.

También puedes usar Ollama ya instalado en Windows. Instálalo desde [ollama.com/download/windows](https://ollama.com/download/windows) y descarga el modelo una vez:

```powershell
ollama pull qwen3.5:9b
```

Después abre **Qwen Local** desde el acceso directo. La API se usa únicamente en `127.0.0.1:11434`. Git for Windows es necesario para la clonación opcional desde GitHub. La instalación y el uso diario no requieren administrador si eliges una carpeta donde puedas escribir.

## Datos privados y proyectos

Todo el almacenamiento de la aplicación está junto al ejecutable instalado, aunque el proyecto esté en otro disco:

```text
CarpetaDeInstalacion/
  QwenLocal.exe
  LocalWorkspace/
    Projects/       # destino predeterminado de los repositorios clonados
    Chats/          # conversaciones y borradores JSON
      <chat-id>/Tasks/<task-id>/Task.md  # inventario y progreso por bloques
    Versions/       # diario y estados anteriores/posteriores de cada cambio
    workspace.json # proyectos registrados, contexto y memoria por proyecto
  OllamaRuntime/   # opcional
  models/          # opcional
```

Los chats y versiones no se guardan dentro de un repositorio clonado ni dentro de proyectos externos. La carpeta `LocalWorkspace/`, los modelos, el runtime y los artefactos de build están excluidos de Git. La desinstalación conserva `LocalWorkspace` y el motor/modelo opcional; puedes copiarlos para migrar tus datos. La app necesita escritura en su carpeta de instalación.

## Uso

- La barra lateral permite abrir proyectos y retomar chats. Puede ocultarse desde el encabezado.
- `+` añade rutas de archivos de texto o abre una carpeta. También puedes pegar rutas absolutas de Windows con espacios, preferiblemente entre acentos graves o comillas.
- El compositor crece al escribir; `Ctrl + Enter` envía. El botón se convierte en **Detener** durante la inferencia o clonación. Una transacción de escritura que ya está aplicándose finaliza o se revierte; no se corta a la mitad.
- La actividad muestra fases comprobables: inventario, búsqueda, generación, validación, respaldo y aplicación, con tiempo transcurrido. No muestra razonamiento interno del modelo. La descripción que se transmite es un borrador hasta que el JSON completo y sus operaciones pasan la validación.
- La búsqueda de nombres y contenido se hace localmente. Qwen recibe fragmentos relevantes y turnos recientes, no todo el proyecto. El historial completo permanece en disco. El indicador muestra una estimación del uso de contexto; Configuración permite ajustar tokens y turnos, sin cambiar el modelo.
- **Nueva conversación** vacía mensajes, actividad, contador de contexto y la conexión lógica del chat anterior. Ollama recibe mensajes nuevos; no se arrastra un historial ni un identificador de contexto anterior. El modelo puede permanecer cargado en GPU.
- **Memoria del proyecto** guarda hasta 1500 caracteres de notas manuales. Un chat nuevo empieza sin adjuntarlas: abre Memoria y guarda para usarlas en ese chat. Los archivos leídos no pueden añadir notas persistentes ni conceder permisos.
- Las rutas de resultados son clicables; el menú contextual abre la ubicación en Explorer. Los bloques de código conservan su contenido y no se convierten en enlaces rotos.

## Permisos por tarea

| Opción | Comportamiento |
|---|---|
| Pedir aprobación | Presenta cada diff antes de escribir y confirma clones. Es la opción inicial de una instalación nueva. |
| Aprobar por mí | Aplica ediciones de archivos dentro del proyecto con respaldo; pide revisar carpetas, clones y operaciones externas. |
| Acceso completo | Usa las rutas que indicas para la tarea y aplica las operaciones permitidas, incluidos lotes masivos y clones HTTPS de GitHub, sin confirmar cada paso. Mantiene respaldos, hashes y rutas protegidas. |

El modo elegido se conserva entre arranques. En Pedir aprobación y Aprobar por mí, una ruta externa requiere confirmación. En Acceso completo, indicar la ruta en el prompt o seleccionar el proyecto concede acceso para esa tarea, sin habilitar otras rutas propuestas por el modelo. Se revocan las autorizaciones temporales al terminar. Ningún modo permite que Qwen modifique chats, versiones, `.git`, modelos o el runtime, ni habilita una terminal libre.

## Cambios, carpetas y recuperación

El motor admite reemplazos literales, parches por contexto exacto, creación de archivos de texto, renombrado y movimiento de archivos, creación de carpetas vacías y movimiento/renombrado de subcarpetas. No se sobrescriben destinos existentes ni se mueve la raíz autorizada.

También admite `replace_all` sobre un archivo o carpeta: Python busca las coincidencias y calcula el diff. Puede limitarse a identificadores completos o incluir variantes de mayúsculas mediante `ignore_case`. El inventario muestra ambos recuentos, incluso cuando el exacto es cero. Sigue siendo un reemplazo textual y puede afectar cadenas/comentarios. Los reemplazos masivos y eliminaciones se confirman salvo en Acceso completo. Eliminar requiere un archivo nombrado expresamente y el hash capturado por Python; mantiene respaldo en todos los modos.

Una operación de carpeta se propone sola, hasta 2 GB. Conserva binarios y carpetas vacías, rechaza symlinks/junctions y directorios protegidos o de dependencias (`.git`, `node_modules`, `.venv`, modelos). Los archivos internos se pueden editar en una tarea posterior. La edición de texto admite archivos compatibles de hasta 64 MB.

Antes de escribir se valida el contenido actual, se guardan las versiones anterior y posterior y se persiste un diario. Se revalida después del respaldo. Si falla el lote se intenta revertirlo y se conservan los respaldos. **Versiones** muestra todos los cambios retenidos y sus diffs; **Deshacer** revierte la última operación aplicada, también tras reiniciar. Puedes deshacer varias operaciones consecutivas. Si un archivo cambió después, la app rechaza la reversión para conservarlo.

La propuesta aparece dentro de la respuesta del chat, con añadidos en verde, eliminaciones en rojo, selector de archivo y ajuste de líneas. **Aplicar cambios** y **Cancelar** están en esa misma tarjeta; no se abre un diálogo aparte. No se escribe mientras espera tu decisión. Una vez aplicada, la tarjeta se puede desplegar y el chat conserva un enlace a la versión para volver a mostrar el diff después de reiniciar. El resumen recibe las rutas reales del hilo de trabajo; no declara éxito si esa lista falta.

Si el proceso se interrumpió durante una transacción, no se permiten nuevas escrituras hasta usar **Versiones → Recuperar interrupción**. La recuperación comprueba que cada archivo corresponda al estado anterior o al propuesto; un cambio ajeno requiere revisión manual del respaldo.

## Trabajo por bloques con Markdown

Los reemplazos globales siempre se dividen en lotes acotados. Configuración permite activar el inventario de funciones antes de interpretar la tarea. Es una cola finita con las operaciones solicitadas, sin frameworks de agentes:

1. Python inventaría funciones y coincidencias y escribe `Task.md` en la carpeta privada del chat. `Functions.jsonl` conserva el índice completo en disco; la vista Markdown muestra hasta 5000 definiciones.
2. Qwen prepara las parejas de nombres y operaciones. Python fija su ámbito a las rutas autorizadas.
3. Para cada pareja, se buscan todos los usos de texto y se reparten sus líneas con contexto en bloques pequeños. Cada consulta de revisión lleva mensajes nuevos: instrucciones, extracto compacto de `Task.md` y el bloque actual. No incluye el historial completo del chat ni de los bloques anteriores.
4. Se guardan resúmenes públicos e incertidumbres en el Markdown. Cada aviso debe citar una ruta y texto presente en los fragmentos; los avisos sin evidencia verificable se descartan como afirmaciones y se registra la incidencia. La cita no demuestra que el riesgo semántico sea correcto. Python calcula el diff del lote y lo presenta dentro del chat; Acceso completo lo aplica automáticamente.
5. Se aplica con respaldo, se comprueban hashes y coincidencias antiguas restantes, y solo entonces se marca el bloque como verificado y se pasa al siguiente.

El botón **Plan por bloques y Task.md** permite leer el registro, abrir el Markdown o reanudar una cola pausada. Después de reiniciar, abre el mismo chat y reanuda desde ese botón. Se comparan los archivos con el diario de versiones para evitar repetir un bloque ya aplicado. Si los archivos cambian fuera de la tarea, se detiene la reanudación; si usas Deshacer sobre un bloque activo, vuelve a quedar pendiente. Los bloques anteriores se conservan si detienes o cancelas el actual.

`task.json` es el registro validado por Python; `Task.md` es su representación legible. Editar una casilla del Markdown no falsifica un cambio aplicado. Las tareas anteriores quedan en sus carpetas; cada chat tiene una tarea activa. Los parches complejos conservan el flujo normal de un único diff: la cola se limita a renombrados literales y operaciones explícitas sobre archivos.

Python usa AST para funciones Python y patrones aproximados en otros lenguajes. No garantiza resolver imports, sobrecargas o funciones distintas con el mismo nombre. Los proyectos pueden superar 10000 archivos y 100 ventanas de revisión: se recorren progresivamente, sin cargar todo su contenido. Cada lote admite hasta 25 archivos y 4 MB de entrada; un archivo mayor se procesa solo, hasta 64 MB. Se admiten también NDJSON/JSONL, lockfiles, scripts y otros textos de código; se excluyen binarios y dependencias. Al terminar se comprueban los hashes y se vuelve a buscar el nombre anterior en todo el ámbito, incluidos archivos nuevos. Un fallo conserva los lotes ya aplicados, con sus versiones, y pausa el resto; cada lote se revierte si falla su propia escritura.

En NDJSON/JSONL/TSV, Python cuenta y sustituye las coincidencias en todos los registros; Qwen recibe hasta tres muestras por archivo para evitar repetir miles de instantáneas casi iguales. Task.md identifica ese muestreo. Los cambios completos y los hashes se verifican localmente. Los diffs automáticos se cargan al desplegarlos, para que un archivo de datos grande no bloquee la interfaz antes de aplicar.

## Instrucciones y arnés editables

- `Instructions.md`, junto a `QwenLocal.exe`, contiene las instrucciones del modelo. Se relee al iniciar una tarea o bloque. El botón del plan permite abrirlo. El instalador conserva las personalizaciones de ese archivo en actualizaciones; mantén una copia antes de editarlo.
- `TaskLedger.py` implementa inventario, cola, contextos nuevos, Markdown y reanudación.
- `FileOperations.py` valida rutas, tipos, coincidencias y cambios; `ChangeHistory.py` guarda versiones y recupera transacciones.
- `ChatWindow.py` coordina permisos, confirmaciones y trabajadores; `OllamaClient.py` gestiona streaming y salida estructurada.

Los módulos Python están en el repositorio fuente. Cambiar el Markdown de instrucciones no permite saltarse los controles de Python. El arnés no ejecuta instrucciones tomadas de Task.md o de archivos del proyecto.

Si una respuesta se corta, la app diferencia el límite de salida, un stream interrumpido y un JSON mal formado. Hace como máximo un reintento compacto y nunca aplica un plan parcial. El chat conserva solo metadatos de diagnóstico (motivo de fin, tokens, tamaño y fase), sin guardar la respuesta JSON cruda ni el razonamiento.

## Clonar desde GitHub

Ejemplo: `Clona https://github.com/owner/repo en E:\Repos`. Sin destino explícito se usa el proyecto seleccionado, inicialmente `LocalWorkspace/Projects`. También puedes dar nombres: Qwen propone URLs que deben revisarse. Una lista antigua de comandos se interpreta como datos para extraer URLs y destinos; nunca se ejecuta su texto.

La app permite hasta 20 URLs HTTPS canónicas de GitHub por tarea. Usa una invocación fija de `git clone`, configuración aislada y `core.longpaths` solo para esa operación. Desactiva hooks, filtros externos, protocolos locales y Git LFS automático. Solo permite Git Credential Manager instalado junto al Git seleccionado para reutilizar una cuenta existente. Los clones terminan primero en una carpeta temporal; los destinos existentes se omiten y los fallos se reportan por repositorio. Los clones completos aparecen en Proyectos.

## Desarrollo y pruebas

```powershell
cd E:\QwenCodex
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r Requirements.txt
.\Run_Qwen_Local.bat
.\.venv\Scripts\python.exe -m pytest -q
```

El lanzador también admite el motor portátil. Para crear el instalador instala [Inno Setup](https://jrsoftware.org/isdl.php) y ejecuta `Build_Installer.ps1`. El script instala la versión fijada de PyInstaller dentro de `.venv`, construye `dist/QwenLocal` y crea el asistente en `release`. No empaqueta datos de usuario ni los 9 GB del modelo: el asistente puede copiarlos de una instalación local elegida.

Revisa [SECURITY.md](SECURITY.md) para las fuentes del arnés, los controles, las pruebas y sus límites. Se trata de validación en la aplicación, no de un sandbox de Windows ni de una auditoría independiente de seguridad.
