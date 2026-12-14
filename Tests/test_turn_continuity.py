from types import SimpleNamespace as NS

import pytest

from FileOperations import FileOperations
from RepositoryFollowup import intent, audit_links, auxiliary_jobs, previous_fork
from RepositoryJobs import Fork
from TurnPlanner import planning_notes, recall


def test_links_read_only(tmp_path):
    root = tmp_path / "bend-editor"
    root.mkdir()
    doc = root/"README.md"
    text = ("[missing](missing.md)\n[exists](README.md#test)\n"
            "[docs](https://example.org/a?secret=1)\n"
            "[external](https://bend-editor.example.org/page)\n"
            "[outside](../private.md)\n~~~\n[ignored](not.md)\n~~~")
    text += "\n\x60[text](url)\x60\n[template](commit-pinned-url)\n"
    doc.write_text(text)
    files = FileOperations()
    files.set_working_root(root)
    result = audit_links(files,root,lambda:False,print)
    assert "2 destinos externos distintos, 1 con el nombre" in result
    assert "Sin destino en disco: 1" in result and "README.md:1" in result
    assert "secret" not in result and "private" not in result and "not.md" not in result
    assert "plantilla excluidos: 1" in result
    assert doc.read_text()==text


def test_intents():
    assert intent("Ahora, dentro de la documentación busca links de bend-editor")=="links"
    assert intent("Ahora también haz exactamente lo mismo pero con sus auxiliares o referencias.")=="aux"
    for text in ("No hagas lo mismo con sus auxiliares","Redacta un prompt, haz lo mismo con auxiliares",
                 "Revisa y corrige los links","Haz lo mismo solo con dos auxiliares","¿Hay referencias?"):
        assert intent(text) is None


def test_scoped_memory_and_references(tmp_path):
    src = tmp_path/"repos"
    out = tmp_path/"custom"
    prompt = f"""Clona el repositorio en {src}.
Guarda la copia en {out}.
Cambia los nombres de todas las funciones.
GitHub Link: https://github.com/test/charts
Auxiliares/Referencias:
- https://github.com/reduxjs/redux-toolkit
- https://github.com/reduxjs/react-redux
- \x60victory-vendor\x60, dentro de Victory: https://github.com/FormidableLabs/victory
### Repositorio Modificado
Nombre Nuevo: bend-charts
"""
    job = Fork(src/"charts",out/"bend-charts","bend-charts",prompt,"A")
    msgs = [dict(role="user",content=prompt),dict(role="assistant",content="https://github.com/fake/repo",report_id="1")]
    saved = [dict(id="1",state="applied",validation={"fork_id":job.key()})]
    assert previous_fork("A",msgs,saved)==job
    assert previous_fork("B",msgs,saved) is None
    saved[0]["state"]="undone"
    assert previous_fork("A",msgs,saved) is None
    jobs,skipped = auxiliary_jobs(job)
    assert not skipped and len(jobs)==3
    assert jobs[src/"victory"][1].source==src/"victory/packages/victory-vendor"
    assert jobs[src/"react-redux"][1].target==out/"bend-react-redux"


def test_recall_and_queue(tmp_path):
    history = [dict(role="user",content="Revisa mi calendario de cumpleaños"),
               dict(role="assistant",content="Guardé calendario.html en el escritorio"),
               dict(role="user",content="otro tema "*150)]
    old = recall(history,"vuelve al calendario",620)
    assert sum(len(r["content"]) for r in old)<=620
    assert "calendario.html" in str(old)
    calls = []
    def ask(messages,*args,**kwargs):
        calls.append(messages)
        return {"message":"criterio "+str(len(calls))}
    worker=NS(task_store=(NS(chats_dir=tmp_path),"session"),model="local",client=NS(chat=ask),
              context_tokens=8192,ledger=None,after_clone=False,progress=NS(emit=print),
              prompt="Hola",isInterruptionRequested=lambda:False)
    assert planning_notes(worker)=="" and not calls
    worker.prompt="Analiza este caso. Verifica el resultado. Indica problemas. "*40
    plan = planning_notes(worker)
    assert len(calls)==2 and plan==planning_notes(worker) and len(calls)==2
    assert all(len(msgs)==2 for msgs in calls)


def test_execution_memory_only_uses_this_chat_and_active_scope(tmp_path):
    from TurnPlanner import execution_memory

    root = tmp_path / "active"
    def entry(path, state="applied"):
        return dict(state=state, label="Edit files", after=[dict(path=str(path), sha256="hash")])
    versions = {
        "kept": entry(root / "main.ts"),
        "undone": entry(root / "undone.ts", "undone"),
        "outside": entry(tmp_path / "other" / "outside.ts"),
        "other-chat": entry(root / "unrelated.ts"),
    }
    history = [
        dict(role="assistant", content="I edited imaginary.ts", report_ids=["kept", "undone"]),
        dict(role="assistant", content="Another operation", version_id="outside"),
    ]
    result = execution_memory(history, versions, [root])
    assert "main.ts" in result
    for name in ("undone.ts", "outside.ts", "imaginary.ts", "unrelated.ts"):
        assert name not in result
