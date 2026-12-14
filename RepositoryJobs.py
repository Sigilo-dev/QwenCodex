"""Sequential checkout jobs. Only the supervisor holds the whole assignment."""
from dataclasses import dataclass
from pathlib import Path
import re

from FileOperations import FileAccessError, PreparedChanges, decode_text, sha256, tree_fingerprint
from GitHubClone import clone_candidates, extract_github_repositories
from ProjectRename import prepare_rename
from RepositoryIntelligence import validate_syntax


def primary_repositories(prompt):
    parts = re.split(r"(?im)^\s*[-*# ]*(?:auxiliares|referencias|references|auxiliary)\b", prompt)
    for i in range(1, min(len(parts), 16)):
        primary = extract_github_repositories(" ".join(parts[:i]))
        if primary:
            break
    else:
        return extract_github_repositories(prompt)
    if not re.search(
            r"(?i)\b(?:clona\w*|clone)\b.{0,45}\b(?:ambos|todos|both|all|auxiliares)\b", prompt):
        return primary
    return extract_github_repositories(prompt)


def split_checkouts(steps, plan):
    """Bind every unit to exactly one original target, including blocked targets."""
    for step in steps:
        named = [p for p in plan.targets if re.search(
            r"(?i)(?<![\w.-])" + re.escape(p.name) + r"(?![\w.-])", step)]
        # A single unqualified delivery belongs to the primary repository.
        # Never duplicate it in every dependency or redirect it from a blocked primary.
        if not named and re.match(r"(?i)^(?:crea\w*|create|genera\w*|write)\b", step) and not re.search(
                r"(?i)\b(?:ambos|todos|cada|both|all|each)\b", step):
            named = list(plan.targets)[:1]
        for path in named or plan.targets:
            yield step, path


def fork_spec(prompt):
    if not re.search(r"(?i)\b(?:renombr\w*|cambia\w*.{0,35}nombres?|rename)\b", prompt):
        return None
    if not re.search(r"(?i)\b(?:todas? (?:las )?funciones|all (?:the )?functions)\b", prompt):
        return None
    if re.search(r"(?i)\b(?:excepto|except|no renombr\w*|sin renombr\w*|dry run|solo analiza|do not rename)\b", prompt):
        return None
    clean = prompt.replace("*", "").replace(chr(96), "")
    brand = re.search(r"(?im)^\s*[-# ]*(?:nombre nuevo|nuevo nombre|new name)\s*:\s*([a-z][\w-]{0,80})\s*$", clean)
    if not brand:
        return None
    roots = []
    for fragment in re.split(r"[\n;]|\.\s+", clean):
        if re.search(r"(?i)\b(?:guarda\w*|destino final|save|output|copia modificada)\b", fragment):
            try:
                roots.extend(clone_candidates(fragment))
            except RuntimeError:
                return None
    if len(set(roots)) != 1:
        return None
    name = brand[1].lower()
    if not re.fullmatch("[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*", name):
        return None
    root = roots[0]
    return name, root if root.name.casefold() == name else root / name


def original_folder(prompt):
    for sentence in re.split(r"[\n;]|\.\s+", prompt):
        if re.search(r"(?i)\b(?:clona|clone)\b", sentence):
            paths = clone_candidates(sentence)
            if len(paths) == 1:
                return paths[0]


@dataclass
class Fork:
    source: Path
    target: Path
    brand: str
    prompt: str
    chat_id: str

    def phases(self):
        yield "Copia de trabajo"
        yield "Funciones y paquetes"
        if re.search(r"(?i)\b(?:rutas|paths|reestructur\w*)\b", self.prompt):
            yield "Rutas del paquete"
        yield "Referencias y documentación"
        yield "Verificación final"

    def key(self):
        return sha256(f"{self.chat_id}|{self.source}|{self.target}|{self.prompt}".encode())

    def run(self, worker, phase, entries):
        files = worker.files
        src, dst = map(files.require_authorized, (self.source, self.target))
        if src.is_relative_to(dst) or dst.is_relative_to(src):
            raise FileAccessError("La copia debe estar fuera del original.")
        records = [e for e in entries if e["state"] == "applied" and
                   (e.get("validation") or {}).get("fork_id") == self.key()]
        stages = {e["validation"]["phase"] for e in records}
        copy = next((e["directory"] for e in records if (e.get("directory") or {}).get("operation") == "copy_directory"), None)
        progress = worker.progress.emit
        cancelled = worker.isInterruptionRequested
        progress(f"{phase} · {src.name} → {dst.name}")
        if cancelled():
            raise FileAccessError("Cancelado.")
        if phase == "Copia de trabajo" and not dst.exists():
            if records:
                raise FileAccessError("La copia registrada ya no está en su destino. Revisa Versions.")
            if not dst.parent.is_dir():
                raise FileAccessError(f"Falta la carpeta de destino {dst.parent}.")
            plan = files._prepare_copy(src, dst, phase, clean_checkout=True)
        else:
            if not copy or not dst.is_dir() or dst.is_symlink():
                raise FileAccessError(f"No puedo atribuir esta carpeta a la tarea. Conservé {dst} sin sobrescribirla.")
            if phase == "Copia de trabajo":
                self.verify(copy, records)
            if phase in stages and phase != "Referencias y documentación":
                return self.reply(f"✓ {phase} ya registrado en Versions.")
            if phase == "Funciones y paquetes":
                plan = prepare_rename(files, dst, self.brand, progress, cancelled, True, getattr(worker, "task_store", None), source_name=src.name)
                if isinstance(plan, str):
                    return self.reply(plan)
                if plan is None:
                    raise FileAccessError("No encontré código JavaScript o TypeScript para el renombrado semántico.")
            elif phase == "Rutas del paquete":
                folder = dst / "packages" / src.name
                if not folder.is_dir():
                    return self.reply("No hay un subpaquete con el nombre original.")
                plan = files.prepare_changes([dict(operation="move_directory", path=str(folder),
                    destination=str(folder.with_name(self.brand)))], phase)
                plan.validation = {}
            elif phase == "Referencias y documentación":
                plan = self.references(files, cancelled)
                if not plan:
                    return self.reply("✓ No quedan referencias editables en este lote.")
            else:
                return self.verify(copy, records)
        if cancelled():
            raise FileAccessError("Cancelado.")
        plan.validation = dict(plan.validation or {}, fork_id=self.key(), phase=phase)
        return dict(kind="proposal", message=phase, _plan=plan,
                    changes=[dict(operation="copy" if phase == "Copia de trabajo" else "replace", path=str(dst))])

    @staticmethod
    def reply(message):
        return dict(kind="reply", message=message, changes=[], _creation_verified=True)

    def references(self, files, cancelled):
        before, after = {}, {}
        old = self.source.name
        docs = re.search(r"(?i)\b(?:markdown|readme|documentaci[oó]n|documentation)\b", self.prompt)
        moved = (self.target / "packages" / self.brand).is_dir() and not (self.target / "packages" / old).exists()
        token = re.compile(r"(?i)(?<![\w./-])" + re.escape(old) + r"(?![\w.-])")
        for path in files.iter_files([self.target]):
            if cancelled():
                raise FileAccessError("Cancelado.")
            if not moved and (not docs or path.suffix.lower() != ".md"):
                continue
            if path.suffix.lower() not in {".md", ".json", ".yaml", ".yml", ".js", ".mjs", ".ts", ".tsx", ".cjs"}:
                continue
            if re.search("(?i)license|notice|credits|authors|copyright", path.name):
                continue
            data = files.read_bytes(path)
            original = decode_text(data)
            text = original.text
            if moved:
                text = re.sub(r"(?<![\w-])packages/" + re.escape(old) + r"(?![\w-])",
                              "packages/" + self.brand, text)
            if docs and path.suffix.lower() == ".md":
                text = "".join(line if re.search(r"(?i)https?://|copyright|license|©|attribution", line)
                               else token.sub(self.brand, line) for line in text.splitlines(True))
            if text != original.text:
                before[path], after[path] = data, text.encode(original.encoding)
                if len(after) == 20:
                    break
        if after:
            return PreparedChanges(before, after, {p: sha256(v) for p, v in before.items()},
                files._make_diffs(before, after), "Referencias y documentación", bulk=True,
                validation=validate_syntax(before, after), task_scopes=tuple(files.task_scopes))

    def verify(self, copy, records):
        expected = dict(copy["fingerprint"])
        renamed = 0
        mapping = None
        for record in reversed(records):
            op = record.get("directory") or {}
            if op.get("operation") == "move_directory":
                old, new = (Path(op[k]).relative_to(self.target).as_posix() for k in ("path", "destination"))
                expected = {(new + k[len(old):] if k == old or k.startswith(old + "/") else k): v
                            for k, v in expected.items()}
            for item in record.get("after", []):
                expected[Path(item["path"]).relative_to(self.target).as_posix()] = item["sha256"]
            if record["validation"].get("symbols"):
                mapping = record
            if not record["validation"].get("upgrade_of"):
                renamed += record["validation"].get("renamed", 0)
        if any(e["validation"].get("skipped") for e in records):
            raise FileAccessError("Quedan conflictos de símbolos en la copia. Revisa Versions antes de continuar.")
        if tree_fingerprint(self.target) != expected:
            raise FileAccessError("La copia difiere de los cambios registrados. Revisa Versions antes de continuar.")
        if tree_fingerprint(self.source, clean_checkout=True) != copy["fingerprint"]:
            raise FileAccessError("El original cambió durante el trabajo. No pude verificar la equivalencia.")
        message = f"**{self.brand}** · Copia verificada en \x60{self.target}\x60.\n\n"
        message += f"{renamed} funciones renombradas. El original sigue intacto."
        if mapping:
            report = mapping["validation"]
            message += (f"\n\n{report['batches']} grupos en serie · {report['scanned']} archivos JS/TS · "
                        f"{report['replacements']} ubicaciones editadas. "
                        f"Conservé {len(report['preserved_methods'])} métodos para mantener sus contratos.")
            if report.get("generated"):
                message += f" Conservé {len(report['generated'])} archivos generados con suma de integridad."
            if "edges" in report:
                message += f" {report['mode']} · {report['edges']} relaciones de llamada resueltas."
            examples = sorted((r for r in report["symbols"] if r["status"] == "renamed"),
                              key=lambda r: -len(r["uses"]))[:3]
            for row in examples:
                message += f"\n- \x60{row['old']}\x60 → \x60{row['next']}\x60 · {row['path']}"
        message += "\n\n" + ((mapping or {}).get("validation", {}).get("functional_check")
                             or "Pruebas funcionales del proyecto pendientes.")
        return dict(self.reply(message), _report_id=mapping["id"] if mapping else None)
