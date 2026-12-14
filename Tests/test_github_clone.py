from pathlib import Path
from urllib.parse import quote

import pytest


import GitHubClone
from GitHubClone import (
    GitHubCloneError,
    GitHubCloneWorker,
    GitHubRepository,
    extract_destination_folder,
    extract_github_repositories,
    parse_clone_proposal,
    validate_github_url,
)


def make_checkout(command):
    meta = Path(command[-1]) / ".git"
    meta.mkdir(parents=True)
    (meta / "HEAD").write_text("ref: refs/heads/main")
    (meta / "config").write_text('[remote "origin"]\nurl = ' + command[-2])


def test_normalizes_github_https_url():
    repository = validate_github_url("https://github.com/Sigilo-dev/QwenCodex")
    assert repository.url == "https://github.com/Sigilo-dev/QwenCodex.git"
    assert repository.name == "QwenCodex"


def test_only_recognizes_git_credential_manager_next_to_git(tmp_path):
    git = tmp_path / "Git" / "cmd" / "git.exe"
    git.parent.mkdir(parents=True)
    helper = tmp_path / "Git" / "mingw64" / "bin" / "git-credential-manager.exe"
    helper.parent.mkdir(parents=True)
    git.touch()
    helper.touch()
    assert GitHubClone._safe_git_credential_helper(str(git)) == "manager"

    helper.unlink()
    arbitrary = tmp_path / "Git" / "mingw64" / "bin" / "git-credential-evil.exe"
    arbitrary.touch()
    assert GitHubClone._safe_git_credential_helper(str(git)) is None


def test_extracts_deduplicated_github_links_from_prompt():
    prompt = (
        "Clona https://github.com/example/One.git y "
        "[Two](https://github.com/example/Two). También One: https://github.com/example/One"
    )
    assert [item.name for item in extract_github_repositories(prompt)] == ["One", "Two"]


@pytest.mark.parametrize("url", [
    "git@github.com:owner/repo.git",
    "http://github.com/owner/repo",
    "https://evilgithub.com/owner/repo",
    "https://user@github.com/owner/repo",
    "https://github.com/owner/repo/tree/main",
    "https://github.com/owner/repo?download=1",
    "https://github.com/owner/CON",
])
def test_rejects_urls_outside_the_github_clone_allowlist(url):
    with pytest.raises(GitHubCloneError):
        validate_github_url(url)


def test_parses_structured_qwen_repository_proposal_and_deduplicates():
    repositories = parse_clone_proposal({
        "repositories": [
            {"url": "https://github.com/example/one"},
            {"url": "https://github.com/example/two.git"},
            {"url": "https://github.com/example/one.git"},
        ],
        "note": "No se ejecutan comandos.",
    })
    assert [item.url for item in repositories] == [
        "https://github.com/example/one.git",
        "https://github.com/example/two.git",
    ]


def test_parses_only_github_urls_from_an_old_command_response():
    result = {
        "message": (
            "git config --global core.longpaths true\n"
            "git clone https://github.com/example/repo E:\\Repos\\repo\n"
        )
    }
    repositories = parse_clone_proposal(result)
    assert repositories == [GitHubRepository("https://github.com/example/repo.git", "repo")]


def test_rejects_unsafe_url_in_qwen_proposal():
    with pytest.raises(GitHubCloneError):
        parse_clone_proposal({"repositories": [{"url": "https://example.com/owner/repo"}]})


def test_proposal_is_limited_to_twenty_unique_repositories():
    too_many = {"repositories": [
        {"url": f"https://github.com/example/repo-{index}"} for index in range(21)
    ]}
    with pytest.raises(GitHubCloneError, match="20"):
        parse_clone_proposal(too_many)


def test_extracts_existing_destination_folder_from_clone_prompt(tmp_path):
    root = tmp_path / "Washer Repos"
    root.mkdir()
    prompt = f'Clona https://github.com/example/repo.git en "{root}" estos repositorios.'
    assert extract_destination_folder(prompt) == root.resolve()


def test_recovers_root_from_old_malformed_path_link_with_spaces(tmp_path):
    root = tmp_path / "Washer Repos"
    root.mkdir()
    destination = root / "pretext"
    prefix, suffix = str(destination).rsplit(" ", 1)
    encoded_prefix = quote(prefix, safe="")
    prompt = (
        "Clona estas librerías:\n"
        "git clone [https://github.com/example/pretext](https://github.com/example/pretext) "
        f"[{prefix}](qwenlocal://open?path={encoded_prefix}) {suffix}"
    )
    assert extract_destination_folder(prompt) == root.resolve()


def test_recovers_root_from_bare_clone_command_destination_with_spaces(tmp_path):
    root = tmp_path / "Washer Repos"
    root.mkdir()
    prompt = f"git clone https://github.com/example/pretext {root / 'pretext'}"
    assert extract_destination_folder(prompt) == root.resolve()


def test_clone_worker_runs_only_fixed_github_clone_and_commits_to_new_folder(tmp_path, monkeypatch):
    root = tmp_path / "repos"
    root.mkdir()
    git_executable = tmp_path / "Git" / "cmd" / "git.exe"
    git_executable.parent.mkdir(parents=True)
    git_executable.touch()
    credential_manager = tmp_path / "Git" / "mingw64" / "bin" / "git-credential-manager.exe"
    credential_manager.parent.mkdir(parents=True)
    credential_manager.touch()
    calls = []
    monkeypatch.setattr(GitHubClone.shutil, "which", lambda _: str(git_executable))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "url.file://evil/.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/")

    class FakeProcess:
        stdout = iter(["Cloning into repo...\n"])

        def wait(self):
            return 0

    def fake_popen(command, **kwargs):
        calls.append((command, kwargs))
        assert Path(kwargs["env"]["GIT_CONFIG_GLOBAL"]).is_file()
        make_checkout(command)
        return FakeProcess()

    monkeypatch.setattr(GitHubClone.subprocess, "Popen", fake_popen)
    results = []
    errors = []
    worker = GitHubCloneWorker(root, [GitHubRepository("https://github.com/example/repo.git", "repo")])
    worker.finished_cloning.connect(lambda paths, issues: (results.extend(paths), errors.extend(issues)))
    worker.run()

    assert results == [str(root / "repo")]
    assert errors == []
    assert (root / "repo").is_dir()
    command, kwargs = calls[0]
    assert command[0] == str(git_executable)
    assert command.count("clone") == 1
    assert "core.longpaths=true" in command
    assert "credential.helper=manager" in command
    assert command[-3] == "--"
    assert command[-2] == "https://github.com/example/repo.git"
    assert kwargs["shell"] is False
    assert kwargs["stdin"] is GitHubClone.subprocess.DEVNULL
    assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert kwargs["env"]["GIT_CONFIG_NOSYSTEM"] == "1"
    assert kwargs["env"]["GIT_ALLOW_PROTOCOL"] == "https"
    assert Path(kwargs["env"]["GIT_CONFIG_GLOBAL"]).is_file() is False
    assert "GIT_CONFIG_COUNT" not in kwargs["env"]
    assert "GIT_CONFIG_KEY_0" not in kwargs["env"]
    assert "GIT_CONFIG_VALUE_0" not in kwargs["env"]
    assert "--global" not in command
    assert "-c" in command and "credential.helper=" in command


def test_clone_worker_reports_partial_success_and_continues_after_failure(tmp_path, monkeypatch):
    root = tmp_path / "repos"
    root.mkdir()
    monkeypatch.setattr(GitHubClone.shutil, "which", lambda _: "git")

    class FakeProcess:
        def __init__(self, command):
            self.returncode = 1 if command[-2].endswith("bad.git") else 0
            self.stdout = iter(["fatal: rejected\n"] if self.returncode else [])

        def wait(self):
            return self.returncode

    def fake_popen(command, **kwargs):
        if not command[-2].endswith("bad.git"):
            make_checkout(command)
        return FakeProcess(command)

    monkeypatch.setattr(GitHubClone.subprocess, "Popen", fake_popen)
    results, errors = [], []
    worker = GitHubCloneWorker(root, [
        GitHubRepository("https://github.com/example/good.git", "good"),
        GitHubRepository("https://github.com/example/bad.git", "bad"),
        GitHubRepository("https://github.com/example/also-good.git", "also-good"),
    ])
    worker.finished_cloning.connect(lambda paths, issues: (results.extend(paths), errors.extend(issues)))
    worker.run()

    assert results == [str(root / "good"), str(root / "also-good")]
    assert len(errors) == 1 and "bad" in errors[0]
    assert (root / "good").is_dir()
    assert (root / "also-good").is_dir()
    assert not (root / "bad").exists()
    assert sorted(path.name for path in root.iterdir()) == ["also-good", "good"]


def test_clone_worker_never_overwrites_existing_destination(tmp_path, monkeypatch):
    root = tmp_path / "repos"
    root.mkdir()
    existing = root / "repo"
    existing.mkdir()
    (existing / "keep.txt").write_text("keep", encoding="utf-8")
    calls = []
    monkeypatch.setattr(GitHubClone.shutil, "which", lambda _: "git")
    monkeypatch.setattr(GitHubClone.subprocess, "Popen", lambda *a, **k: calls.append(a))
    results, errors = [], []
    worker = GitHubCloneWorker(root, [GitHubRepository("https://github.com/example/repo.git", "repo")])
    worker.finished_cloning.connect(lambda paths, issues: (results.extend(paths), errors.extend(issues)))
    worker.run()

    assert results == []
    assert errors and "not overwritten" in errors[0]
    assert calls == []
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert list(root.iterdir()) == [existing]


def test_clone_worker_revalidates_repository_before_git(tmp_path):
    root = tmp_path / "repos"
    root.mkdir()
    with pytest.raises(GitHubCloneError):
        GitHubCloneWorker(root, [GitHubRepository("https://evil.test/owner/repo", "repo")])

@pytest.mark.parametrize("template", [r"\{nombre-repo}", "{nombre-repo}", "/{repo}", r"\<nombre-repo>", ""])
def test_clone_label_selects_original_even_before_folder_exists(tmp_path, template):
    root = tmp_path / "originales"
    prompt = (f"Clona https://github.com/example/repo\nOriginal clonado: {root}{template}\n"
              f"Copia modificada: {tmp_path / 'otros'}")
    assert extract_destination_folder(prompt) == root
    assert not root.exists()


def test_new_folder_with_spaces_and_ambiguous_paths(tmp_path):
    root = tmp_path / "una carpeta nueva"
    assert extract_destination_folder(f'Clona en "{root}" y analiza') == root
    assert extract_destination_folder(f"Destino: {root}") == root
    assert extract_destination_folder(f"git clone https://github.com/a/b {root}") == root
    with pytest.raises(GitHubCloneError):
        extract_destination_folder(f"{root}\n{tmp_path / 'other'}")


def test_nested_creation_after_approval_and_cancellation(tmp_path, monkeypatch):
    root = tmp_path / "new" / "nested"
    repo = validate_github_url("https://github.com/example/repo")
    monkeypatch.setattr(GitHubClone.shutil, "which", lambda _: "git")
    worker = GitHubCloneWorker(root, [repo])
    worker.cancel()
    worker.run()
    assert not root.exists()

    class Process:
        stdout = []
        def __init__(self, command, **kwargs):
            make_checkout(command)

        def wait(self):
            return 0

    monkeypatch.setattr(GitHubClone.subprocess, "Popen", Process)
    GitHubCloneWorker(root, [repo]).run()
    assert (root / "repo" / ".git" / "HEAD").is_file()


def test_block_invalid_destination(tmp_path):
    with pytest.raises(GitHubCloneError):
        GitHubClone.validate_clone_root(tmp_path / ".git" / "new")
    (tmp_path / "file").touch()
    with pytest.raises(GitHubCloneError):
        GitHubClone.validate_clone_root(tmp_path / "file" / "new")

def test_continue_reuses_checkout_after_a_question(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import ChatWindow as ui

    repo = tmp_path / "three.js"
    repo.mkdir()
    target = tmp_path / "forks"
    target.mkdir()
    prompt = (
        f"Clona este repositorio. Original clonado: {tmp_path}\n"
        f"Guardaremos la copia modificada en {target}\n"
        "Repositorio Original\nGitHub Link: https://github.com/mrdoob/three.js\n"
        "Repositorio Modificado\nNombre Nuevo: bend-3d\n"
    )
    # Stub metadata parsing here to target the conversation-resume logic.
    monkeypatch.setattr(ui, "fork_spec", lambda text: ("bend-3d", target / "bend-3d") if text == prompt else None)
    monkeypatch.setattr(ui, "original_folder", lambda _: tmp_path)
    monkeypatch.setattr(ui, "verified_checkout", lambda root, reference: root == repo)
    calls = []
    window = SimpleNamespace(
        conversation=[{"role": "user", "content": prompt},
                      {"role": "assistant", "content": "Stopped during copy."},
                      {"role": "user", "content": "Que significa eso?"},
                      {"role": "assistant", "content": "Fallo de copia."}],
        orchestration=SimpleNamespace(isHidden=lambda: True),
        files=SimpleNamespace(working_root=repo), composer=SimpleNamespace(clear=lambda: None),
        _add_message=lambda *_: None, _begin_repository_jobs=lambda *args: calls.append(args),
    )
    assert ui.ChatWindow._resume_repository_job(window, "Continúa")
    assert calls[0][2] == prompt and repo in calls[0][1].targets
    window.conversation.append({"role": "user", "content": "Crea el archivo note.txt"})
    assert not ui.ChatWindow._resume_repository_job(window, "Continúa")
