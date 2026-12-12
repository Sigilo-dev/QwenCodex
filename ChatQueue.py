"""One independent inference at a time alongside the foreground conversation."""
from collections import deque

from PySide6.QtCore import QObject, Signal, Slot

from FileOperations import FileAccessError, FileOperations, parse_prompt_paths
from OllamaClient import OllamaClient


class ChatQueue(QObject):
    changed = Signal()
    problem = Signal(str)

    def __init__(self, workspace, factory, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.factory = factory
        self.jobs = deque()
        self.worker = None

    def contains(self, chat_id):
        return any(chat["id"] == chat_id for chat, _ in self.jobs)

    def enqueue(self, parent_id, prompt, source, model, tokens):
        root = source.require_authorized(source.working_root, request_access=False)
        if any(not source.resolve_path(raw).is_relative_to(root) for raw in parse_prompt_paths(prompt)):
            raise FileAccessError("Choose the requested project first. Background analysis stays inside it.")
        if len(self.jobs) >= 12:
            raise FileAccessError("Queue full. Wait for a result or cancel a job.")
        if any(chat["project"] == str(root) and worker.prompt == prompt for chat, worker in self.jobs):
            raise FileAccessError("This task is already queued for this project.")
        files = FileOperations(source.protected_roots)
        files.set_working_root(root)
        files.task_scopes = (root,)
        files.repository_enabled = source.repository_enabled
        files.repository_budget = source.repository_budget
        worker = self.factory(OllamaClient(), files, prompt, [], [], model, tokens)
        worker.read_only = True
        files.cancelled = worker.isInterruptionRequested
        chat = self.workspace.new_chat(str(root))
        chat.update(parent_id=parent_id, title_custom=True,
                    messages=[{"role": "user", "content": prompt}])
        self._save(chat, "Queued")
        self.jobs.append((chat, worker))
        self._advance()
        return chat["id"]

    def _save(self, chat, state):
        chat["job_status"] = state
        chat["title"] = f"[{state}] " + " ".join(chat["messages"][0]["content"].split())[:48]
        self.workspace.save_chat(chat, activate=False)

    def _advance(self):
        if self.jobs and self.worker is None:
            chat, self.worker = self.jobs[0]
            self.result = ("Failed", "The worker returned no result.")
            self.worker.completed.connect(self._completed)
            self.worker.failed.connect(self._failed)
            self.worker.finished.connect(self._finished)
            self.worker.start()
        self.changed.emit()

    @Slot(dict)
    def _completed(self, result):
        usage = result.get("_usage")
        if usage:
            self.jobs[0][0]["token_usage"] = usage
        self.result = ("Ready", result["message"])

    @Slot(str)
    def _failed(self, error):
        self.result = ("Failed", error)

    @Slot()
    def _finished(self):
        chat, worker = self.jobs.popleft()
        state, text = self.result
        if worker.isInterruptionRequested():
            state, text = "Cancelled", "Task cancelled."
        chat["messages"].append({"role": "assistant", "content": text})
        try:
            self._save(chat, state)
        except OSError as error:
            self.problem.emit(str(error))
        self.worker = None
        self._advance()

    def cancel(self, chat_id):
        for chat, worker in self.jobs:
            if chat["id"] == chat_id:
                if worker is self.worker:
                    worker.requestInterruption()
                    worker.client.cancel()
                else:
                    self._save(chat, "Cancelled")
                    self.jobs.remove((chat, worker))
                    self.changed.emit()
                return
