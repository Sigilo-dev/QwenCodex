"""Bulk binding rename over an isolated virtual TypeScript workspace."""
import json
import os
from pathlib import Path
import re
import subprocess

from FileOperations import FileAccessError, PreparedChanges, decode_text, sha256
from RepositoryIntelligence import validate_syntax


def requested_brand(prompt):
    if re.search(r"(?i)\b(?:explica\w*|cómo|how to|ejemplo de prompt|explícame|simula\w*|dry run|solo analiza)\b", prompt):
        return None
    if (not re.search(r"(?i)\b(?:todas?\s+(?:las\s+)?s?funcio(?:nes|ens)|all\s+(?:the\s+)?functions)\b", prompt)
            or not re.search(r"(?i)renombr|cambi\w*.{0,50}nombre|prefij|rename|prefix", prompt)
            or re.search(r"(?i)\b(?:no|sin|evita|never|without|don't|not)\s+(?:renombr\w*|cambi\w*|rename|renaming|prefix)\b", prompt)
            or re.search(r"(?i)\b(?:excepto|except)\b", prompt)):
        return None
    unquoted = re.search(r"(?i)\b(?:prefijo|prefix|nombre|llame|name it|fork|como)\s+(?:de\s+)?([a-z][a-z0-9]*(?:[-_][a-z0-9]+)+)\b", prompt)
    if unquoted:
        return unquoted[1].lower()
    match = re.findall(r"""(?i)(?:["'\x60“«]|(?:prefijo|prefix|nombre|llame|como|name it|fork)\s*[:=]?\s+)([a-z][a-z0-9]*(?:[-_][a-z0-9]+)*)\s*(?=["'\x60”»]|[.,;]|$)""", prompt)
    return match[-1].lower() if match and match[-1].lower() not in {"fork","nombre","proyecto","paquete"} else None


def compile_map(data, cancelled):
    engine = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "nodejs/node.exe"
    if os.name != "nt":
        engine = Path("/usr/bin/node")
    helper = Path(__file__).parent / "Compiler/rename.cjs"
    if not engine.is_file() or not (helper.parent / "node_modules/typescript/lib/typescript.js").is_file():
        raise FileAccessError("El análisis de símbolos necesita Node.js y el compilador TypeScript local.")
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    with subprocess.Popen([str(engine), str(helper)], cwd=helper.parent, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        payload = json.dumps(data, ensure_ascii=False).encode()
        try:
            for _ in range(1200):
                if cancelled():
                    raise FileAccessError("Análisis cancelado.")
                try:
                    output, error = proc.communicate(payload, timeout=.5)
                    break
                except subprocess.TimeoutExpired:
                    payload = None
            else:
                raise FileAccessError("El compilador agotó el tiempo de análisis.")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    if proc.returncode:
        detail = next((s for s in error.decode(errors="replace").splitlines() if "Error:" in s), "")
        raise FileAccessError("TypeScript no pudo validar el cambio. " + detail[:240])
    return json.loads(output)


def prepare_rename(files, root, brand, progress, cancelled, rename_package=True):
    root = files.require_authorized(root)
    raw, sources, packages, aliases = {}, {}, {}, {}
    progress("1/3 · Inventariando archivos y paquetes…")
    for path in files.iter_files([root]):
        if cancelled():
            raise FileAccessError("Cancelado.")
        rel = path.relative_to(root).as_posix()
        if path.suffix.lower() not in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"} and path.name not in {
                "package.json", "tsconfig.json", "pnpm-lock.yaml"}:
            continue
        files.require_task_scope(path)
        raw[path] = files.read_bytes(path)
        text = decode_text(raw[path]).text
        base = path.parent.relative_to(root).as_posix()
        if path.name in {"package.json","tsconfig.json"}:
            try:
                config = json.loads(text)
            except ValueError:
                continue
            if path.name == "package.json" and isinstance(config.get("name"), str):
                packages[config["name"]] = base
            for name, targets in config.get("compilerOptions", {}).get("paths", {}).items():
                aliases.setdefault(name, []).extend(f"{base}/{t}" for t in targets if isinstance(t, str))
        elif path.name != "pnpm-lock.yaml":
            sources[rel] = text
    if not sources:
        return None
    old = next((name for name in packages if name == root.name.lower()), None)
    if not old:
        old = next((name for name in packages if name + "-monorepo" in packages), None)
    if not old and len(packages) == 1:
        old = next(iter(packages))
    if not rename_package or old == brand:
        old = None
    if old and (brand in packages or brand + "-monorepo" in packages):
        raise FileAccessError("Ya hay otro paquete con ese nombre en el proyecto.")
    for name, base in packages.items():
        aliases.setdefault(name, [f"{base}/src/index", f"{base}/index"])
        aliases.setdefault(name + "/*", [f"{base}/src/*", f"{base}/*"])
    progress(f"2/3 · Resolviendo símbolos en {len(sources)} archivos de JavaScript y TypeScript…")
    package_rename = {"old": old, "replacement": brand} if old else None
    result = compile_map(dict(files=sources, brand=brand, paths=aliases, packageRename=package_rename), cancelled)
    progress(f"3/3 · Validando {result['renamed']} funciones y sus referencias…")
    before, after = {}, {}
    for path, data in raw.items():
        if cancelled():
            raise FileAccessError("Cancelado.")
        rel = path.relative_to(root).as_posix()
        original = decode_text(data)
        updated = result["output"].get(rel, original.text)
        if old:
            key = re.escape(old)
            if path.name == "package.json":
                updated = re.sub(r'("name"\s*:\s*")'+key+r'(?="|-(?:monorepo|workspace)")', r"\g<1>"+brand, updated)
                updated = re.sub(r'(")'+key+r'(?="\s*:\s*"workspace:)', r"\g<1>"+brand, updated)
                updated = re.sub(r'(--filter\s+)'+key+r'(?=\s|")', r"\g<1>"+brand, updated)
            elif path.name == "pnpm-lock.yaml":
                updated = re.sub(r"(?m)^([ ]{6})"+key+r":(?=\s*$)", r"\g<1>"+brand+":", updated)
        if updated != original.text:
            before[path], after[path] = data, updated.encode(original.encoding)
    if not after:
        if result["already"] and not result["skipped"]:
            return f"✓ {result['already']} funciones ya tienen el prefijo solicitado."
        raise FileAccessError("No se encontraron funciones renombrables sin conflictos.")
    # The TypeScript compiler checks parsed source, including valid merged type/value names.
    report = validate_syntax({p:v for p,v in before.items() if p.suffix == ".json"},
                             {p:v for p,v in after.items() if p.suffix == ".json"})
    report["syntax_passed"].extend(str(root / p) for p in result["output"])
    report.update(replacements=result["references"], count_kind="symbol locations",
                  renamed=result["renamed"], total=result["total"], skipped=result["skipped"],
                  skipped_details=result["skippedDetails"],
                  already=result["already"], brand=brand, package=bool(old), scanned=len(sources))
    return PreparedChanges(before, after, {p: sha256(v) for p,v in raw.items()},
                           files._make_diffs(before, after), f"Rename functions · {brand}", bulk=True,
                           validation=report, task_scopes=tuple(files.task_scopes))
