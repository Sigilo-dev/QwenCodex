from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QThread, Signal


class GitHubCloneError(RuntimeError):
    pass


@dataclass(frozen=True)
class GitHubRepository:
    url: str
    name: str


def validate_github_url(value: str) -> GitHubRepository:
    raw = value.strip().rstrip(".,;:!?)")
    try:
        parsed = urlsplit(raw)
        if ("?" in raw or "#" in raw or parsed.scheme.lower() != "https"
                or parsed.hostname != "github.com"
                or parsed.username is not None or parsed.password is not None
                or parsed.port is not None or parsed.query or parsed.fragment):
            raise ValueError
        parts = parsed.path.strip("/").split("/")
        if len(parts) != 2:
            raise ValueError
        owner, name = parts
        if name.lower().endswith(".git"):
            name = name[:-4]
        windows_reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                            *(f"lpt{i}" for i in range(1, 10))}
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+", owner)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+", name)
                or owner in {".", ".."} or name in {".", ".."}
                or name.endswith(".") or name.casefold() in windows_reserved):
            raise ValueError
    except (ValueError, UnicodeError):
        raise GitHubCloneError(
            "Solo se permiten URLs HTTPS de GitHub con el formato https://github.com/owner/repo."
        ) from None
    return GitHubRepository(f"https://github.com/{owner}/{name}.git", name)


def extract_github_repositories(prompt: str) -> list[GitHubRepository]:
    candidates = re.findall(r"(?i)https://github\.com/[^\s<>\"'`()\[\]{}]+", prompt)
    repositories: list[GitHubRepository] = []
    seen = set()
    for candidate in candidates:
        repository = validate_github_url(candidate)
        if repository.url.casefold() not in seen:
            repositories.append(repository)
            seen.add(repository.url.casefold())
    if len(repositories) > 20:
        raise GitHubCloneError("La app permite clonar hasta 20 repositorios por solicitud.")
    return repositories


def extract_destination_folder(prompt: str) -> Path | None:
    from FileOperations import parse_prompt_paths

    markers = list(re.finditer(r"(?i)\b(?:en|hacia|into|to|destino(?:\s+en)?)\s+", prompt))
    for marker in reversed(markers):
        tail = prompt[marker.end():].splitlines()[0]
        try:
            paths = parse_prompt_paths(tail)
        except (OSError, ValueError):
            continue
        for raw in paths:
            path = Path(raw).expanduser()
            try:
                if path.is_dir() and not path.is_symlink():
                    return path.resolve()
            except OSError:
                continue
    return None


class GitHubCloneWorker(QThread):
    progress = Signal(str)
    completed = Signal(list)
    failed = Signal(str)

    def __init__(self, root: Path, repositories: list[GitHubRepository], parent=None):
        super().__init__(parent)
        self.root = root.resolve()
        self.repositories = repositories

    def run(self):
        git = shutil.which("git")
        if not git:
            self.failed.emit("No se encontró Git for Windows. Instálalo y vuelve a intentarlo.")
            return
        if not self.root.is_dir() or self.root.is_symlink():
            self.failed.emit("La carpeta destino ya no está disponible.")
            return

        destinations = [self.root / repository.name for repository in self.repositories]
        if any(destination.exists() or destination.is_symlink() for destination in destinations):
            self.failed.emit("Un destino ya existe. No se sobrescribió ningún archivo.")
            return

        staged_paths: list[Path] = []
        moved_paths: list[Path] = []
        staging_root: Path | None = None
        try:
            staging_root = Path(tempfile.mkdtemp(prefix=".qwenlocal-clone-", dir=self.root))
            hooks = staging_root / "empty-hooks"
            hooks.mkdir()
            env = os.environ.copy()
            env["GIT_TERMINAL_PROMPT"] = "0"
            env["GIT_LFS_SKIP_SMUDGE"] = "1"
            for index, repository in enumerate(self.repositories, start=1):
                self.progress.emit(f"Clonando {index}/{len(self.repositories)} · {repository.name}…")
                staged = staging_root / repository.name
                command = [
                    git,
                    "-c", f"core.hooksPath={hooks}",
                    "-c", "filter.lfs.smudge=",
                    "-c", "filter.lfs.process=",
                    "clone", "--progress", "--", repository.url, str(staged),
                ]
                process = subprocess.Popen(
                    command,
                    cwd=str(self.root),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    shell=False,
                )
                tail: list[str] = []
                if process.stdout:
                    for line in process.stdout:
                        line = line.strip()
                        if line:
                            tail.append(line)
                            tail = tail[-8:]
                            if any(word in line.lower() for word in ("receiving objects", "resolving deltas", "error:")):
                                self.progress.emit(f"{repository.name} · {line[-120:]}")
                code = process.wait()
                if code != 0:
                    detail = " ".join(tail)[-500:]
                    raise GitHubCloneError(
                        f"Git no pudo clonar {repository.name} (código {code}). {detail}".strip()
                    )
                staged_paths.append(staged)

            for staged, destination in zip(staged_paths, destinations):
                if destination.exists() or destination.is_symlink():
                    raise GitHubCloneError(f"El destino apareció durante la descarga: {destination}")
                os.rename(staged, destination)
                moved_paths.append(destination)
        except Exception as exc:
            rollback_errors = []
            for destination in reversed(moved_paths):
                try:
                    staged = staging_root / destination.name if staging_root else None
                    if staged and staged.parent.exists() and destination.exists() and not staged.exists():
                        os.rename(destination, staged)
                except OSError as rollback_error:
                    rollback_errors.append(f"{destination}: {rollback_error}")
            if staging_root:
                shutil.rmtree(staging_root, ignore_errors=True)
            detail = str(exc)
            if rollback_errors:
                detail += " No se pudo revertir completamente: " + "; ".join(rollback_errors)
            self.failed.emit(detail)
            return

        if staging_root:
            shutil.rmtree(staging_root, ignore_errors=True)
        self.completed.emit([str(path) for path in destinations])
