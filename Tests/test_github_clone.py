from pathlib import Path

import pytest

import GitHubClone
from GitHubClone import (
    GitHubCloneError,
    GitHubCloneWorker,
    GitHubRepository,
    extract_destination_folder,
    extract_github_repositories,
    validate_github_url,
)


def test_normalizes_github_https_url():
    repository = validate_github_url("https://github.com/Sigilo-dev/QwenCodex")
    assert repository.url == "https://github.com/Sigilo-dev/QwenCodex.git"
    assert repository.name == "QwenCodex"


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
])
def test_rejects_urls_outside_the_github_clone_allowlist(url):
    with pytest.raises(GitHubCloneError):
        validate_github_url(url)


def test_extracts_existing_destination_folder_from_clone_prompt(tmp_path):
    root = tmp_path / "Washer Repos"
    root.mkdir()
    prompt = f'Clona https://github.com/example/repo.git en "{root}" estos repositorios.'
    assert extract_destination_folder(prompt) == root.resolve()


def test_clone_worker_runs_only_fixed_clone_and_commits_to_new_folder(tmp_path, monkeypatch):
    root = tmp_path / "repos"
    root.mkdir()
    calls = []
    monkeypatch.setattr(GitHubClone.shutil, "which", lambda _: "C:/Git/git.exe")

    class FakeProcess:
        stdout = iter(["Cloning into repo...\n"])

        def wait(self):
            return 0

    def fake_popen(command, **kwargs):
        calls.append((command, kwargs))
        Path(command[-1]).mkdir()
        return FakeProcess()

    monkeypatch.setattr(GitHubClone.subprocess, "Popen", fake_popen)
    results = []
    worker = GitHubCloneWorker(root, [GitHubRepository("https://github.com/example/repo.git", "repo")])
    worker.completed.connect(lambda paths: results.extend(paths))
    worker.run()

    assert results == [str(root / "repo")]
    assert (root / "repo").is_dir()
    command, kwargs = calls[0]
    assert command[0] == "C:/Git/git.exe"
    assert command.count("clone") == 1
    assert command[-3] == "--"
    assert kwargs["shell"] is False
    assert kwargs["stdin"] is GitHubClone.subprocess.DEVNULL


def test_clone_worker_keeps_batch_out_of_destination_if_one_clone_fails(tmp_path, monkeypatch):
    root = tmp_path / "repos"
    root.mkdir()
    monkeypatch.setattr(GitHubClone.shutil, "which", lambda _: "git")

    class FakeProcess:
        def __init__(self, command):
            self.command = command
            self.returncode = 1 if command[-2].endswith("bad.git") else 0
            self.stdout = iter(["fatal: rejected\n"] if self.returncode else [])

        def wait(self):
            return self.returncode

    def fake_popen(command, **kwargs):
        if not command[-2].endswith("bad.git"):
            Path(command[-1]).mkdir()
        return FakeProcess(command)

    monkeypatch.setattr(GitHubClone.subprocess, "Popen", fake_popen)
    errors = []
    worker = GitHubCloneWorker(root, [
        GitHubRepository("https://github.com/example/good.git", "good"),
        GitHubRepository("https://github.com/example/bad.git", "bad"),
    ])
    worker.failed.connect(errors.append)
    worker.run()

    assert errors and "bad" in errors[0]
    assert not (root / "good").exists()
    assert not (root / "bad").exists()
    assert list(root.iterdir()) == []
