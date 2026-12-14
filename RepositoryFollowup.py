"""Task memory reconstructed from user instructions and applied Versions only."""
from collections import Counter
from pathlib import Path
import os
import re
from urllib.parse import unquote, urlsplit

from FileOperations import FileAccessError, decode_text, is_link
from GitHubClone import GitHubCloneError, extract_github_repositories
from RepositoryJobs import Fork, fork_spec, original_folder, primary_repositories


def intent(text):
    if re.search(r"(?i)https?://|[a-z]:[\\/]|(?:^|\s)(?:prompt|plantilla|ejemplo|simula|imagina|explica|template|example)\b",text):
        return None
    if (re.search(r"(?i)\b(?:links?|enlaces?|urls?|hiperv[ií]nculos?|v[ií]nculos?)\b",text)
            and re.search(r"(?i)\b(?:busca\w*|revisa\w*|verifica\w*|comprueba\w*|f[ií]jate|detecta|identifica|lista|hay|cu[aá]les|find|check|audit\w*)\b",text)
            and not re.search(r"(?i)\b(?:no (?:busques|revises|verifiques)|sustitu\w*|re[e]?mplaz\w*|cambia\w*|corrige|borra\w*|elimina\w*|actualiza\w*|fix|remove|replace|edit|edita\w*)\b",text)):
        return "links"
    if (re.search(r"(?i)\b(?:auxiliares|referencias|auxiliaries|references|dependencias)\b",text)
            and re.search(r"(?i)\b(?:haz|repite|aplica|realiza|procesa|do|repeat|apply)\b",text)
            and re.search(r"(?i)\b(?:lo mismo|igual|mism[oa] (?:proceso|flujo|tarea)|the same|repite)\b",text)
            and not re.search(r"(?i)\b(?:no|sin|nunca|solo|s[oó]lo|excepto|menos|excluye|only|except|not|never|don't|si|podr[ií]a|c[oó]mo|plan|antes)\b",text)):
        return "aux"


def previous_fork(chat_id, messages, entries):
    versions = {e["id"]:e for e in entries if e.get("state")=="applied"}
    reports = set()
    for m in reversed(messages):
        if m.get("role") == "assistant":
            for key in m.get("report_ids") or [m.get("report_id")]:
                entry = versions.get(key)
                if entry:
                    reports.add((entry.get("validation") or {}).get("fork_id"))
            continue
        prompt = m["content"]
        if not re.search(r"(?i)https://github\.com/",prompt):
            continue
        spec = fork_spec(prompt)
        if not spec:
            return None
        root, repos = original_folder(prompt), primary_repositories(prompt)
        if not root or len(repos)!=1:
            return None
        job = Fork(root/repos[0].name,spec[1],spec[0],prompt,chat_id)
        return job if job.key() in reports else None


def auxiliary_jobs(job):
    sections = re.split(r"(?im)^\s*[-*# ]*(?:auxiliares|referencias|references|auxiliary)\b",job.prompt)
    if len(sections)<2:
        raise GitHubCloneError("Falta la sección de auxiliares en el encargo anterior.")
    block = re.split(r"(?im)^\s*(?:#+\s*|[-* ]*(?:repositorio modificado|nombre nuevo)\b)",sections[-1],1)[0]
    prefix = job.brand.split("-")[0]
    jobs, skipped, seen = {}, [], set()
    for line in block.splitlines():
        for url in re.findall(r"https?://[^\s<>\x60()\[\]]+",line,re.I):
            try:
                repo, = extract_github_repositories(url)
            except (ValueError, GitHubCloneError):
                skipped.append("Referencia sin URL de repositorio GitHub compatible.")
                continue
            if repo.url.casefold() in seen:
                continue
            seen.add(repo.url.casefold())
            checkout = job.source.parent/repo.name
            if checkout == job.source or checkout in jobs or len(jobs)>=20:
                raise GitHubCloneError("Hay destinos duplicados o demasiadas referencias.")
            sub = re.search(r"(?i)\x60([a-z0-9_-]+)\x60,?\s+(?:dentro de|inside|within)\b",line)
            source = checkout/"packages"/sub[1] if sub else checkout
            slug = re.sub("[^a-z0-9]+","-",source.name.lower()).strip("-")
            brand = prefix+"-"+slug
            target = job.target.parent/brand
            if not slug or target == job.target or target in [item.target for _,item in jobs.values()]:
                raise GitHubCloneError("Dos auxiliares comparten nombre de salida. Indica nombres distintos.")
            jobs[checkout] = (repo,Fork(source,target,brand,job.prompt,job.chat_id))
    if not jobs:
        raise GitHubCloneError("No encontré auxiliares con enlaces de repositorio compatibles.")
    return jobs, skipped


_LINK = re.compile(r"""(?i)\]\(\s*<?([^\s)>]+)|\b(?:href|src)\s*=\s*["']([^"']+)|^\s*\[[^\]]+\]:\s*<?([^\s>]+)|(https?://[^\s<>"'\x60)]+)""")


def audit_links(files, folder, cancelled, progress):
    root = files.require_task_scope(folder)
    if not root.is_dir():
        raise FileAccessError(f"No encuentro la copia {root}.")
    domains, missing, external, branded = Counter(), [], {}, set()
    count = skipped = local = unresolved = placeholders = 0
    def fail(error):
        raise error
    for base, dirs, names in os.walk(root,onerror=fail):
        if cancelled():
            raise FileAccessError("Cancelado.")
        dirs[:] = [d for d in dirs if d.lower() not in {".git","node_modules","dist","build",".venv"}
                   and not is_link(Path(base)/d)]
        for name in names:
            path = Path(base)/name
            if path.suffix.lower() not in {".md",".mdx",".markdown",".html",".htm",".rst"}:
                continue
            if cancelled():
                raise FileAccessError("Cancelado.")
            try:
                path = files.require_task_scope(path)
                if path.stat().st_size > 8_000_000:
                    skipped += 1
                    continue
                text = decode_text(path.read_bytes()).text
            except (OSError, FileAccessError):
                skipped += 1
                continue
            count += 1
            if count%25==1:
                progress(f"Revisando enlaces · {count} documentos")
            fenced = False
            for n,line in enumerate(text.splitlines(),1):
                if line.lstrip().startswith(("\x60\x60\x60","~~~")):
                    fenced = not fenced
                    continue
                if fenced:
                    continue
                # Markdown code spans contain examples rather than rendered links.
                if path.suffix.lower() in {".md",".markdown",".mdx"}:
                    line = re.sub(r"(?<!\x60)(\x60+)(?!\x60).*?\1(?!\x60)", "", line)
                for match in _LINK.finditer(line):
                    raw = next(g for g in match.groups() if g).rstrip(".,;")
                    if raw in {"commit-pinned-url","YOUR_URL_HERE","INSERT_URL_HERE"}:
                        placeholders += 1
                        continue
                    place = f"{path.relative_to(root).as_posix()}:{n}"
                    try:
                        parsed = urlsplit(raw)
                        if parsed.hostname and parsed.scheme in ("","http","https"):
                            url = parsed.hostname + parsed.path
                            domains[parsed.hostname] += 1
                            external.setdefault(url,place)
                            if root.name.casefold() in url.casefold():
                                branded.add(url)
                        elif not parsed.scheme and parsed.path:
                            target = unquote(parsed.path)
                            if target.startswith(("/","\\")) or ":" in target:
                                unresolved += 1
                                continue
                            dest = Path(os.path.normpath(path.parent/target))
                            if not dest.is_relative_to(root) or any(is_link(p) for p in (*reversed(dest.parents),dest)):
                                unresolved += 1
                            elif not dest.exists():
                                missing.append((place,raw))
                            else:
                                local += 1
                    except (ValueError,OSError):
                        unresolved += 1
    lines = [f"**{root.name}** · Revisé {count} documentos en \x60{root}\x60.",
             f"Encontré {len(external)} destinos externos distintos, {len(branded)} con el nombre de la copia.",
             f"Rutas relativas existentes en disco: {local}. Sin destino en disco: {len(missing)}."]
    if domains:
        lines.append("Dominios frecuentes · "+", ".join(f"{h} ({k})" for h,k in domains.most_common(6)))
    for place,raw in missing[:5]:
        lines.append(f"- Falta · \x60{place}\x60 → \x60{raw[:140]}\x60")
    for url in sorted(external,key=lambda url:url not in branded)[:6]:
        lines.append(f"- Externo · \x60{external[url]}\x60 → \x60{url[:140]}\x60")
    if placeholders:
        lines.append(f"Marcadores de plantilla excluidos: {placeholders}.")
    if skipped or unresolved:
        lines.append(f"Sin verificar · {skipped} documentos y {unresolved} rutas.")
    lines.append("No consulté Internet ni modifiqué archivos. Un enlace externo no implica que esté roto.")
    return "\n\n".join(lines)
