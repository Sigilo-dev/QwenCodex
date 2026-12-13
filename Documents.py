"""Stage generated pages in memory. Destination paths never come from generated text."""
from pathlib import Path
import re

from PySide6.QtCore import QStandardPaths
from FileOperations import FileAccessError
from OllamaClient import OllamaResponseError
from RepositoryIntelligence import analyze


def page_target(prompt, root, paths):
    if (not re.search(r"(?i)\b(?:html|landing page|p[aá]gina web)\b", prompt)
            or not re.search(r"(?i)\b(?:crea\w*|create|genera\w*|haz\w*|deja\w*|diseña\w*|build|make|write|prepara\w*)\b", prompt)
            or re.search(r"(?i)\b(?:sin crear|no (?:crees|generes)|don't|do not|edita\w*|modifica\w*|varios archivos|separados|multiple files)\b", prompt)):
        return None
    if re.search(r"(?i)\b(?:explica\w*|ejemplo de prompt|how to|explícame|no hagas|no generes|no quiero)\b", prompt):
        return None
    if len(paths) > 1:
        return None
    if paths:
        root = Path(paths[0])
        if root.suffix.lower() == ".html":
            return root
        if not root.is_dir():
            return None
    elif re.search(r"(?i)\b(?:desktop|escritorio)\b", prompt):
        value = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)
        if not value or not Path(value).is_dir():
            raise FileAccessError("Windows no indicó una carpeta de escritorio disponible.")
        root = Path(value)
    if not root:
        return None
    if not paths and not re.search(r"(?i)\b(?:desktop|escritorio)\b", prompt) and re.search(
            r"(?i)\b(?:carpeta|folder|directorio|subfolder)\b|[/\\][\w.-]+\.html", prompt):
        return None
    names = re.findall(r"(?i)(?<![\w.-])([\w-][\w.-]*\.html)\b", prompt)
    if len(names) > 1:
        return None
    if names:
        return Path(root) / names[0]
    title = re.search(r"""["“'«]([^"”'»\n]{1,60})["”'»]""", prompt)
    slug = re.sub(r"[^\w-]+", "-", title[1].lower()).strip("-") if title else ""
    stem = slug or "index"
    target = Path(root) / (stem + ".html")
    i = 1
    while target.exists():
        i += 1
        target = Path(root) / f"{stem}-{i}.html"
    return target


def validate_page(raw, prompt):
    html = re.sub(r"^\x60{3}(?:html)?\s*|\s*\x60{3}$", "", raw.strip(), flags=re.I)
    if not (re.match(r"(?is)^(?:<!doctype html>\s*)?<html\b", html)
            and re.search(r"(?is)<body\b[^>]*>.+</body>\s*</html>\s*$", html)):
        raise FileAccessError("Missing complete html/body tags.")
    if not re.search(r"(?is)<style\b[^>]*>.+?</style>", html):
        raise FileAccessError("Include embedded CSS.")
    if re.search(r"(?i)\b(?:js|javascript)\b", prompt) and not re.search(r"(?is)<script\b[^>]*>.+?</script>", html):
        raise FileAccessError("Include embedded JavaScript.")
    if re.search(r"""(?i)<(?:script|link|img)\b[^>]*\s(?:src|href)\s*=\s*["'](?!data:|#)""", html):
        raise FileAccessError("Use inline resources, no imports.")
    for script in re.findall(r"(?is)<script(?:\s[^>]*)?>(.*?)</script>", html):
        if analyze(Path("inline.js"), script)["syntax_errors"]:
            raise FileAccessError("Invalid JavaScript syntax.")
    targets = set(re.findall(r"""(?i)\b(?:id|name)\s*=\s*["']([^"']+)["']""", html))
    missing = set(re.findall(r"""(?i)<a\b[^>]*\shref\s*=\s*["']#([^"']+)["']""", html)) - targets
    if missing:
        raise FileAccessError("Add missing anchor targets or remove broken links: " + ", ".join(sorted(missing))[:100])
    if analyze(Path("page.html"), html)["syntax_errors"]:
        raise FileAccessError("Invalid HTML syntax.")
    return html


def generate_page(worker, target):
    guidance = ("Write ONLY a complete standalone HTML5 document in the user's language, starting with <!doctype html> "
                "and ending with </html>. No markdown, JSON or explanation. Inline CSS and vanilla JS. "
                "Use polished responsive layout, custom inline SVG illustration or CSS artwork, accessible controls "
                "with working local interactions, no remote assets, no external scripts, no fake transactions. Do not invent specs, prices or performance claims. "
                "Keep under 3000 tokens and close all tags.")
    issue = " Use only anchor links to existing IDs."
    for attempt in range(3):
        if worker.isInterruptionRequested():
            raise FileAccessError("Cancelado.")
        worker.progress.emit(f"Generando {target.name} · intento {attempt+1}/3")
        try:
            response = worker.client.chat([{"role": "system", "content": guidance + issue},
                                           {"role": "user", "content": worker.prompt}],
                                          worker.model, worker.context_tokens, document=True,
                                          on_progress=worker.progress.emit)
            worker.diagnostic.emit(dict(code="complete", **response["_ollama"]))
            html = validate_page(response["content"], worker.prompt)
            if worker.isInterruptionRequested():
                raise FileAccessError("Cancelado.")
            return dict(operation="create", path=str(target), new_text=html)
        except (OllamaResponseError, FileAccessError) as error:
            if attempt == 2 or worker.isInterruptionRequested():
                raise
            issue = f"\nPrevious validation failure: {error}. Regenerate a shorter, simpler valid page."
