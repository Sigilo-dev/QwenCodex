# Qwen Local

Aplicación de escritorio para Windows que conversa con Qwen3.5 ejecutado localmente por Ollama y prepara cambios sobre archivos para revisión humana.

## Requisitos

- Windows 10/11
- Python 3.11 o posterior
- Ollama instalado y ejecutándose en este equipo
- El modelo qwen3.5:9b descargado en Ollama
- Git for Windows para usar la clonación opcional desde GitHub

## Instalación

1. Instala Ollama desde [ollama.com/download/windows](https://ollama.com/download/windows) y abre la aplicación de Ollama.
2. Abre PowerShell y descarga el modelo:

   ```powershell
   ollama pull qwen3.5:9b
   ```

3. Entra en la carpeta del proyecto y crea un entorno virtual:

   ```powershell
   cd E:\QwenCodex
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

4. Instala las dependencias:

   ```powershell
   python -m pip install -r Requirements.txt
   ```

5. Inicia la aplicación:

   ```powershell
   .\Run_Qwen_Local.bat
   ```

El lanzador abre la interfaz y, si existe OllamaRuntime en la carpeta, inicia Ollama en segundo plano usando `models` como directorio local de modelos. Si no existe ese runtime, usa Ollama instalado en Windows.

En esta copia local, el entorno .venv, OllamaRuntime y el modelo quedan en E:\QwenCodex. Esos componentes están excluidos de Git; al clonar el repositorio, instala los requisitos y Ollama siguiendo estos pasos.

## Uso

- Pulsa **Elegir carpeta** para seleccionar el proyecto de trabajo.
- También puedes incluir rutas absolutas de Windows en el prompt. Antes de leer una ruta fuera de las autorizadas, Qwen Local pedirá autorización para esa carpeta durante la sesión.
- Escribe preguntas o instrucciones. La aplicación busca primero archivos por nombre y contenido y manda al modelo fragmentos relevantes, dentro del límite de contexto configurado.
- Las modificaciones se presentan en una vista previa unificada. **Aplicar cambios** es la única acción que escribe en los archivos.
- **Deshacer** revierte la última operación aplicada. El historial sobrevive al reinicio.
- Para clonar, indica los nombres de los repositorios o pega sus URLs HTTPS de GitHub. Incluye una carpeta de destino, por ejemplo: `Clona estos repositorios en E:\Repos`. Si ya elegiste una carpeta con **Elegir carpeta**, también se puede usar como destino.
- Cuando escribes nombres, Qwen propone una lista JSON de URLs. La app enseña cada URL y su ruta destino en **Detalles** y requiere confirmación; si la propuesta no es correcta, cancela y pega las URLs correctas.
- También puedes pegar una lista de comandos antigua: la app toma únicamente URLs válidas de GitHub y la carpeta destino. Nunca ejecuta el texto del comando pegado.
- Si Git for Windows incluye Git Credential Manager, la app puede reutilizar la cuenta ya iniciada para repositorios privados; no guarda credenciales ni acepta helpers configurados por terceros.

## Protección y límites

- Qwen propone operaciones JSON; Python valida rutas, coincidencias, contexto y estado de los archivos antes de presentar el diff.
- La app nunca ejecuta código generado ni comandos arbitrarios. Su única excepción es una invocación fija de `git clone` con URL HTTPS de `github.com`, después de mostrar el destino exacto y recibir confirmación. No ejecuta `git config --global` ni usa la configuración global o del sistema de Git. Solo habilita el helper oficial Git Credential Manager si está instalado junto a Git for Windows; no ejecuta helpers personalizados. Desactiva hooks, filtros externos, protocolos locales y la descarga automática de Git LFS.
- Cada repositorio se clona primero en una carpeta temporal y solo se mueve al destino cuando termina bien. Un fallo no borra los repositorios que sí se descargaron. Los destinos que ya existen se omiten sin sobrescribirlos. Se activa `core.longpaths` solo para esa invocación de Git, sin cambiar la configuración global.
- Solo se leen los tipos de texto y código enumerados en FileOperations.py. Se omiten .git, node_modules, .venv, dist y build, además de archivos binarios.
- Los enlaces simbólicos a rutas fuera de las carpetas autorizadas no se siguen.
- Si un archivo cambia tras preparar la vista previa, la aplicación rechaza el plan.
- Las copias para deshacer y su manifiesto se guardan en `data` junto a la aplicación. Las carpetas autorizadas no se conservan después de cerrar la app; el botón **Deshacer** vuelve a pedir permiso si hace falta.
- La inferencia se hace en Ollama local; el contenido del proyecto no se envía a servicios externos ni se guarda en logs. GitHub solo recibe las peticiones de clonación solicitadas.

## Pruebas

Con el entorno virtual activo:

```powershell
python -m pytest -q
```

## Archivos principales

- Main.py: inicio de la aplicación.
- ChatWindow.py: ventana, mensajes, vista previa y autorización.
- OllamaClient.py: API local y streaming en hilo.
- FileOperations.py: búsqueda, validación, diffs y escritura segura.
- ChangeHistory.py: copias locales y deshacer.
- GitHubClone.py: validación y clonación limitada de repositorios GitHub.
- Styles.qss: tema oscuro.
