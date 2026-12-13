"""Resolve explicit project-wide replacements locally, before model routing."""
import re
from pathlib import Path

from FileOperations import FileAccessError, decode_text, normalize_newlines

EDIT = re.compile(r"(?i)\b(?:ree?mpl[aá]?z\w*|sustitu\w*|cambi(?:a|ar|es|emos)|actualiz\w*|replace|update|change)\b")
SCOPE = re.compile(r"(?i)\b(?:todo(?!\s+(?:el|mi|este)\s+(?!proyecto|repo|c[oó]digo|paquete))|"
                   r"tod[oa]s?\s+(?:(?:la|las|los|esta|estas|estos)\s+)?(?:skill|referencias|menciones|"
                   r"archivos|documentos|apariciones|ocurrencias|biblioteca|librer[ií]a)|"
                   r"all|everywhere|every file|throughout|globalmente|entire)\b")
VERSION = r"\d+(?:\.\d+){1,3}"
SEP = r"[ \t_-]+"
NAME = r"[a-z][a-z0-9]{1,39}"
CONNECT = r"\s+(?:por|a|con|with|to|->|→)\s+"


def version_pattern(name, version):
    number = re.escape(version)
    family = re.escape(name)
    # Match adjacent family and version in either order, never bare version numbers.
    return re.compile(rf"(?i)(?<![\w.])(?:{family}{SEP}{number}(?!\.\d)|{number}{SEP}{family})(?!\w)")


def parse_request(prompt):
    text = re.sub(r"https?://\S+", "", prompt, flags=re.I)
    text = re.sub(r"(?i)\b(?:a[uú]n\s+)?no\s+(?:hagas|hacer|realices)\s+(?:un\s+)?commit\b(?:,?\s*ni push)?", "", text)
    text = re.sub(r"(?i)\bno s[oó]lo\b", "", text)
    if not EDIT.search(text) or not SCOPE.search(text) or re.search(
            r"(?i)\b(?:explica\w*|muestra\w*|ejecuta\w*|simula\w*|prop[oó]n|describe|planifica\w*|"
            r"quiero saber|antes de|analiza\w*|busca\w*|would|explain|show|review|should|dry.run)\b", text):
        return None
    if re.search(r"(?i)\b(?:no|sin|excepto|salvo|exclu\w*|solamente|[uú]nicamente|evita|nunca|"
                 r"don't|not|without|except|only|preview|simula\w*|ejemplo|ejecuta\w*|borra\w*|"
                 r"elimina\w*|crea\w*|renombra\w*|commit|push|pruebas?|tests?|solo(?!\s+dime))\b"
                 r"|[\\/]|[?¿]|\b(?:carpeta|directorio|folder|directory|dentro de|instead|en vez de|si|if)\b", text):
        return None
    if re.search(r"(?i)\.(?:md|py|js|ts|toml|html|json|txt|css|yaml)\b", text):
        return None
    literal = re.findall(r'["\x60]([^"\x60\n]+)["\x60]' + CONNECT + r'["\x60]([^"\x60\n]+)["\x60]', text, re.I)
    if not literal:
        literal = re.findall(r"(?i)\b(?:replace all|ree?mpl[aá]?za todo|cambia todo)\s+"
                             r"([a-z_][\w-]*)" + CONNECT + r"([a-z_][\w-]*)(?=\s*[.!]?\s*$)", text)
    if len(literal) == 1 and literal[0][0] != literal[0][1] and text.count('"') + text.count(chr(96)) <= 4:
        old, new = literal[0]
        if old in new or not old.strip():
            return None
        return re.compile(re.escape(old)), lambda _: new, re.compile(re.escape(new)), old, new
    text = re.sub(r"(?i)\bgpt[ \t_-]+(?=\d)", "", text)
    pair = (rf"(?P<name>{NAME}){SEP}(?P<old>{VERSION}){CONNECT}(?P=name){SEP}(?P<new>{VERSION})",
            rf"(?P<old>{VERSION}){SEP}(?P<name>{NAME}){CONNECT}(?P<new>{VERSION}){SEP}(?P=name)")
    if sum(len(re.findall(pattern, text, re.I)) for pattern in pair) > 1:
        return None
    for pattern in pair:
        match = re.search(r"(?i)(?<![\w.])" + pattern + r"(?!\w|\.\d)", text)
        if not match:
            continue
        name, old, new = match.group("name", "old", "new")
        break
    else:
        # Follow-up such as “se menciona GPT 6.2 Astra ... reemplazándolo por GPT 6.3 Astra”.
        match = re.search(rf"(?i)(?<![\w.])(?P<old>{VERSION}){SEP}(?P<name>{NAME})\b"
                          rf".{{0,130}}?\bree?mpl[aá]?z\w*\s+por\s+(?P<new>{VERSION}){SEP}(?P=name)\b", text)
        if not match:
            return None
        name, old, new = match.group("name", "old", "new")
    if old == new or set(re.findall(VERSION, text)) != {old, new}:
        return None
    return (version_pattern(name, old), lambda m: m[0].replace(old, new),
            version_pattern(name, new), f"{name} {old}", f"{name} {new}")


def prepare(worker):
    request = parse_request(worker.prompt)
    if not request:
        return None
    files = worker.files
    roots = [Path(p) for p in worker.requested_paths] or [files.working_root]
    if len(roots) != 1 or not roots[0] or not roots[0].is_dir():
        return None
    root = files.require_task_scope(roots[0])
    if root == getattr(worker, "projects_home", None):
        return dict(kind="reply", message="Selecciona el proyecto que quieres modificar. La carpeta general contiene varios proyectos.", changes=[])
    pattern, replacement, updated, old, new = request
    worker.progress.emit(f"Buscando referencias a {old} en {root.name}…")
    changes, originals, existing = [], {}, []
    total = scanned = 0
    for path in files.iter_files([root]):
        if worker.isInterruptionRequested():
            raise FileAccessError("Búsqueda cancelada.")
        raw = files.read_bytes(path)
        source = normalize_newlines(decode_text(raw).text)
        scanned += 1
        output, count = pattern.subn(replacement, source)
        if not count:
            if updated.search(source):
                existing.append(path)
            continue
        changes.append(dict(operation="replace", path=str(path), old_text=source, new_text=output))
        originals[path] = raw
        total += count
        if len(changes) > 100:
            return None  # Existing task ledger handles larger batches.
    if not changes:
        message = f"Revisé {scanned} archivos compatibles en \x60{root}\x60. No encontré \x60{old}\x60."
        if existing:
            message += f" Encontré \x60{new}\x60 en estos archivos.\n\n" + "\n".join(f"- \x60{p}\x60" for p in existing)
        return dict(kind="reply", message=message + "\n\nNo hice cambios.", changes=[],
                    _creation_verified=bool(existing))
    label = f"{old} → {new}"
    plan = files.prepare_changes(changes, label, worker.progress.emit)
    if plan.before != originals:
        raise FileAccessError("Un archivo cambió durante la búsqueda. No apliqué la sustitución.")
    plan.bulk = True
    plan.validation.update(project_replacement=label, replacements=total, scanned=scanned)
    return dict(kind="proposal", message=label, changes=changes, _plan=plan)
