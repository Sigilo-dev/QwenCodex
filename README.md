# Qwen Local

Editor local para Windows, PySide6 y Ollama. Modelo fijo `qwen3.5:9b`, sin voz, cuentas, cloud, terminal del modelo ni frameworks de agentes.

## Instalar la aplicación

Ejecuta `QwenLocal-Setup-0.2.1.exe`. El asistente permite elegir la carpeta de instalación; propone `E:\QwenLocal` cuando existe ese disco. Python y PySide6 van incluidos.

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
- La búsqueda de nombres y contenido se hace localmente. Qwen recibe fragmentos relevantes y turnos recientes, no todo el proyecto. El historial completo permanece en disco. El indicador muestra una estimación del uso de contexto; Configuración permite ajustar tokens y turnos, sin cambiar el modelo.
- **Memoria del proyecto** permite escribir hasta 1500 caracteres de preferencias compartidas por sus chats. Solo el usuario edita esa memoria. Los archivos leídos no pueden añadir notas persistentes ni conceder permisos.
- Las rutas de resultados son clicables; el menú contextual abre la ubicación en Explorer. Los bloques de código conservan su contenido y no se convierten en enlaces rotos.

## Permisos por tarea

| Opción | Comportamiento |
|---|---|
| Pedir aprobación | Presenta cada diff antes de escribir y confirma clones. Es la opción inicial de cada arranque. |
| Aprobar por mí | Aplica ediciones de archivos dentro del proyecto con respaldo; pide revisar carpetas, clones y operaciones externas. |
| Acceso completo | Aplica las operaciones permitidas en el ámbito autorizado con los mismos respaldos y validación. No concede acceso global al equipo ni habilita comandos. |

Una ruta externa al ámbito seleccionado requiere autorización explícita para esa tarea. Se revoca al terminar. Al retomar un chat después de reiniciar, las rutas externas se vuelven a autorizar. Ningún modo permite que Qwen modifique chats, versiones, `.git`, modelos o el runtime.

## Cambios, carpetas y recuperación

El motor admite reemplazos literales, parches por contexto exacto, creación de archivos de texto, renombrado y movimiento de archivos, creación de carpetas vacías y movimiento/renombrado de subcarpetas. No se sobrescriben destinos existentes ni se mueve la raíz autorizada.

Una operación de carpeta se propone sola, hasta 2 GB. Conserva binarios y carpetas vacías, rechaza symlinks/junctions y directorios protegidos o de dependencias (`.git`, `node_modules`, `.venv`, modelos). Los archivos internos se pueden editar en una tarea posterior. La edición de texto mantiene los límites de tipos compatibles y 1 MB por archivo.

Antes de escribir se valida el contenido actual, se guardan las versiones anterior y posterior y se persiste un diario. Se revalida después del respaldo. Si falla el lote se intenta revertirlo y se conservan los respaldos. **Versiones** muestra todos los cambios retenidos y sus diffs; **Deshacer** revierte la última operación aplicada, también tras reiniciar. Puedes deshacer varias operaciones consecutivas. Si un archivo cambió después, la app rechaza la reversión para conservarlo.

Si el proceso se interrumpió durante una transacción, no se permiten nuevas escrituras hasta usar **Versiones → Recuperar interrupción**. La recuperación comprueba que cada archivo corresponda al estado anterior o al propuesto; un cambio ajeno requiere revisión manual del respaldo.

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
