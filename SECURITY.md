# Seguridad del arnés local

La ampliación de Repository Intelligence, sus comprobaciones de alcance en ejecución, los parsers, el caché SQLite y el LSP opcional con autorización están documentados en [RepositoryIntelligence.md](RepositoryIntelligence.md). No se incorporaron filtros de contenido ni servicios de moderación. Los comandos de pruebas y validación de tipos del proyecto siguen sin ejecutarse automáticamente con la política actual.

Esta es una revisión de diseño y de controles con pruebas locales; no es una auditoría independiente ni una garantía de aislamiento del sistema operativo.

## Referencias revisadas

- [Aider: integración con Git](https://aider.chat/docs/git.html): historial de cada edición y posibilidad de revertir. Aquí se conserva el estado anterior y posterior en archivos locales, sin hacer commits automáticos en el repositorio del usuario.
- [OpenHands: arquitectura de seguridad](https://github.com/OpenHands/docs/blob/main/sdk/arch/security.mdx): política de confirmación separada de la ejecución y validación de cada acción. Aquí el riesgo se determina por el tipo de operación y sus rutas; una clasificación escrita por el modelo no concede permisos.
- [OWASP: prevención de prompt injection](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html): mínimo privilegio, validar argumentos junto a la herramienta y tratar los datos externos como no confiables. Un prompt del sistema por sí solo no es una barrera de seguridad.

No se incorporó ninguno de esos frameworks ni se ejecutó código descargado de repositorios de arneses. Se implementaron sus medidas aplicables en el motor pequeño de Python.

## Controles implementados

- El modelo fijo solo devuelve JSON. No recibe una terminal, eval, exec, plugins ni herramientas de red. Python acepta una lista cerrada de operaciones de texto y carpetas.
- Rutas canónicas dentro de raíces autorizadas; permisos externos concedidos para la tarea y revocados al finalizar. Los chats, memoria, versiones, .git, modelos y runtime están protegidos contra acceso del modelo.
- Se rechazan symlinks y reparse points/junctions; se validan origen y destino. Mover la carpeta de trabajo está permitido con autorización y respaldo completo, incluyendo Git y dependencias como datos inertes. La ruta del chat sigue el movimiento y Deshacer. Acceso completo puede sobrescribir archivos tras verificar la copia anterior. Se conservan los directorios de destino existentes. No se mueven raíces de disco o carpetas que contienen el almacenamiento privado de la app.
- Pedir aprobación revisa cada diff. Aprobar por mí permite archivos del proyecto y pide revisión para carpetas, operaciones masivas y clones. Las rutas nuevas y ampliaciones de ámbito pasan por un único flujo de autorización: en Acceso completo se conceden automáticamente; en los otros modos el trabajador espera una pregunta en el hilo de Qt y continúa la misma operación al conceder permiso. El modelo solicita operaciones, pero no elige el modo ni la respuesta a la autorización. Se conservan las comprobaciones, los respaldos y el modo seleccionado.
- Los respaldos anteriores y posteriores y el diario JSON se guardan antes de escribir. Escrituras temporales, comprobaciones SHA-256, reversión si falla el lote y recuperación explícita de operaciones interrumpidas.
- Mover carpetas conserva binarios y carpetas vacías, hace un inventario de hashes y copia completa previa. Se limita a una carpeta por operación, hasta 2 GB, sin directorios protegidos o dependencias voluminosas.
- Deshacer y recuperar rechazan cambios ajenos posteriores; no se eliminan archivos nuevos que el usuario haya añadido a una carpeta creada.
- Memoria escrita solo por el usuario, separada por proyecto. Historial de chat completo en disco, selección acotada de turnos en cada petición y búsqueda local de fragmentos. El indicador de contexto es una estimación.
- GitHub se clona con argumentos fijos, HTTPS, configuración aislada, hooks/filtros desactivados y solo el Credential Manager incluido junto al Git seleccionado. No se ejecuta el texto de comandos pegados.
- Una sola instancia por instalación protege el historial de escrituras concurrentes de la aplicación.
- Los renombrados masivos usan lotes de hasta 25 archivos y 4 MB de entrada, con hashes de planificación y de vista previa. Un archivo mayor va solo y no puede superar 64 MB; nunca se carga un proyecto entero para editarlo. Las variantes de capitalización son explícitas en la propuesta. En los modos con revisión solo se eliminan archivos nombrados y leídos. Acceso completo también permite solicitar eliminaciones por categoría dentro de la tarea. El modelo elige las rutas concretas y puede equivocarse. Python comprueba los hashes, pero no puede garantizar que la selección coincida con la intención del usuario. Las subcarpetas se archivan en el mismo volumen que Versions. Al copiar o archivar árboles completos se incluye .git como datos inertes. Hay respaldo en todos los modos y confirmación salvo en Acceso completo. Leer o editar un script no lo ejecuta.
- Las sustituciones mecánicas recorren y verifican todos los archivos del lote; Qwen recibe una muestra inicial acotada. El índice completo queda en Functions.jsonl; el Markdown limita su vista, no el inventario. Cada lote tiene su diario y todos comparten un identificador para Deshacer como unidad lógica. Se comprueban referencias residuales al finalizar.
- Para NDJSON/JSONL/TSV se registran los recuentos completos y el muestreo acotado que recibe Qwen. Muestrear datos para el modelo no limita los reemplazos ni las comprobaciones locales. No implica una revisión semántica de todos los registros.
- Un chat nuevo usa un cliente y mensajes nuevos, reinicia actividad y contador y no adjunta notas de proyecto hasta que el usuario las guarda para ese chat. Mantener los pesos de Ollama en GPU no reutiliza el historial conversacional.
- El trabajo por bloques usa una cola cerrada, mensajes nuevos por fragmento y checkpoints locales. El modelo no marca pasos como aplicados: se verifican hashes, coincidencias y la versión persistida. Los cambios externos bloquean la reanudación. Task.md es dato no confiable y no es fuente de permisos.
- Instructions.md se edita manualmente fuera de las herramientas del modelo; el motor lo protege. Sus instrucciones no amplían la lista de operaciones ni eliminan las comprobaciones de Python.
- La confirmación del diff se hace en la respuesta del chat. Al esperar se conserva el permiso temporal de esa tarea, se bloquean otras operaciones y no hay escrituras. Cancelar invalida la propuesta; un clic duplicado o una señal de una tarjeta anterior no puede aplicar otro lote. El motor vuelve a verificar hashes al confirmar, incluso si la espera fue larga.
- Los avisos de revisión deben citar un archivo del fragmento y texto que Python encuentra literalmente allí. Esto comprueba la fuente de la cita, no la validez semántica de la advertencia. Los avisos sin evidencia se contabilizan en Task.md y no se presentan como hechos.
- Se exige el fin completo del stream y se rechaza done_reason=length, aunque un fragmento parezca JSON válido. Hay un único reintento compacto; los diagnósticos no guardan contenido crudo ni razonamiento.

## Límites reales

La app se ejecuta con la cuenta de Windows del usuario. Los controles son del motor, no un sandbox de Windows: otro proceso con acceso al disco puede cambiar archivos durante una operación. Las comprobaciones reducen ese riesgo, pero no sustituyen aislamiento del sistema operativo. No se promete resistencia absoluta a prompt injection; una edición propuesta puede ser incorrecta aunque pase la validación de contexto textual. Usa Pedir aprobación para trabajos sensibles.

Los chats y respaldos son locales, sin cifrado adicional. La desinstalación los conserva. `.gitignore` evita incluir LocalWorkspace en este repositorio; un push manual forzado fuera de esta app sigue siendo responsabilidad del usuario.

Las pruebas cubren rutas fuera de ámbito, cambios concurrentes, recuperación parcial, respaldos persistentes, movimientos, destinos existentes y la invocación fija de Git. La autenticación privada depende del Git Credential Manager del equipo.
