from types import SimpleNamespace
import threading
import pytest

from WorkQueue import Unit, WorkQueue
from RepositoryFlow import brief, mode
from FileOperations import FileOperations
from OllamaClient import OllamaClient, OllamaError


def test_graph_resume_and_dependency_invalidation(tmp_path):
    path = tmp_path / "tasks.db"
    calls = []
    def run(rev, stop=False):
        def finish(inputs):
            calls.append("final")
            if stop:
                raise InterruptedError
            return inputs["a"] + inputs["b"]
        with WorkQueue(path, "repo", lambda:False, lambda _:None) as q:
            return q.run([Unit("final","1",finish,("a","b")),
                          Unit("a",rev,lambda _:calls.append("a") or rev),
                          Unit("b","2",lambda _:calls.append("b") or "2")])
    with pytest.raises(InterruptedError):
        run("1",True)
    assert run("1")["final"] == "12"
    assert run("3")["final"] == "32"
    assert calls == ["a","b","final","final","a","final"]
    with WorkQueue(path, "repo", lambda:False, print) as q:
        with pytest.raises(ValueError):
            q.run([Unit("a","1",print,("b",)),Unit("b","2",print,("a",))])


def test_bounded_repository_only_scouts(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    files = FileOperations()
    files.repository_storage = tmp_path / "index"
    files.set_working_root(root)
    calls = []
    def chat(messages, *args, **kwargs):
        assert kwargs["direct"] and len(messages)==2
        calls.append(messages)
        return {"order":kwargs["schema"]["properties"]["order"]["items"]["enum"][:8], "message":"Refactored"}
    worker = SimpleNamespace(files=files, task_store=(SimpleNamespace(chats_dir=tmp_path),"test"),
                             prompt="Refactor all files across the repo", model="local", context_tokens=8192,
                             progress=SimpleNamespace(emit=lambda _:None), isInterruptionRequested=lambda:False,
                             client=SimpleNamespace(chat=chat))
    for i in range(44):
        (root / f"file{i}.py").write_text(f"def show{i}(): return 1")
    assert not brief(worker,[root],6000)
    (root / ".git").mkdir()
    notes = brief(worker,[root],6000)
    assert 0 < len(notes) <= 1500 and "Refactored" not in notes and "file0.py" in notes
    assert len(calls)==5
    brief(worker,[root],6000)
    assert len(calls)==5
    (root/"file0.py").write_text("def new_name(): return 222")
    brief(worker,[root],6000)
    assert len(calls)==7
    assert mode(2,20)=="Direct" and mode(10,100)=="Adaptive"


def test_queued_inference_can_be_cancelled():
    a,b = OllamaClient(), OllamaClient()
    entered, release = threading.Event(), threading.Event()
    def generate(*args):
        entered.set()
        release.wait(3)
    a._generate = generate
    b._generate = lambda *args:pytest.fail("concurrent model")
    thread = threading.Thread(target=a.chat,args=([],"local",4096))
    thread.start()
    try:
        assert entered.wait(1)
        threading.Timer(.1,b.cancel).start()
        with pytest.raises(OllamaError):
            b.chat([],"local",4096)
    finally:
        release.set()
        thread.join()
