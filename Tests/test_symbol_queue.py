import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from FileOperations import FileOperations
from ProjectRename import prepare_rename
from RenameReport import RenameReport
from ChangeHistory import ChangeHistory


def test_ordered_workers_keep_duplicate_names_and_reexports_distinct(tmp_path):
    files = FileOperations()
    files.set_working_root(tmp_path)
    for name in ("left", "right"):
        (tmp_path / (name + ".ts")).write_text(
            'export function render(){return "' + name + '"}\n'
            'export const view = () => render();\n')
        (tmp_path / (name + "-consumer.ts")).write_text(
            'import {render} from "./' + name + '.js"; export const state = {render}; render()')
    (tmp_path / "more.ts").write_text("\n".join(f"export function sample{i}(){{}}" for i in range(35)))
    (tmp_path / "barrel.ts").write_text('export {render} from "./left.js"')
    (tmp_path / "page.ts").write_text(
        'import {render} from "./barrel.js"; render(); function wrapper() {'
        'function render(){return 5} return render(); } class Hook { render(){return 1} }')
    (tmp_path / "package.json").write_text('{"name":"old"}')
    (tmp_path / "package-lock.json").write_text(
        '{"name":"old", "packages":{"":{"name":"old"},"node_modules/old":{"name":"old"}}}')
    progress = []
    plan = prepare_rename(files, tmp_path, "bend", progress.append, lambda: False)
    report = plan.validation
    names = {row["path"]:row["next"] for row in report["symbols"] if row["old"] == "render"}
    assert len(set(names.values())) == 3
    assert report["preserved_methods"][0]["old"] == "render"
    assert [r["stage"] for r in report["queue"]] == [
        stage for stage in ("inventory", "rewrite", "verify") for _ in range(report["batches"])]
    assert report["batches"] >= 2
    assert all(not (tmp_path / name).read_text().startswith("import {render as") for name in ["left-consumer.ts","page.ts"])
    for name in ("left", "right"):
        new = names[name + ".ts"]
        assert "render as " + new in plan.after[tmp_path / (name+"-consumer.ts")].decode()
        assert new+"()" in plan.after[tmp_path / (name+"-consumer.ts")].decode()
    assert names["left.ts"]+"()" in plan.after[tmp_path / "page.ts"].decode()
    assert names["page.ts"]+"()" in plan.after[tmp_path / "page.ts"].decode()
    assert "render(){return 1}" in plan.after[tmp_path / "page.ts"].decode()
    import json
    lock = json.loads(plan.after[tmp_path / "package-lock.json"])
    assert lock["name"] == lock["packages"][""]["name"] == "bend"
    assert lock["packages"]["node_modules/old"]["name"] == "old"
    versions = tmp_path / "versions"
    files.apply_changes(plan, ChangeHistory(versions))
    assert ChangeHistory(versions).entries[0]["validation"]["symbols"] == report["symbols"]


def test_filter_symbol_table_by_usage_and_batch():
    app = QApplication.instance() or QApplication([])
    row = dict(batch=1, path="left.ts", old="render", next="bendLeftRender",
               locations=2, line=1, column=12, uses=["left.ts", "consumer.ts"], status="renamed")
    report = dict(batches=2, brand="bend", scanned=3, source_bytes=4400,
                  symbols=[row,dict(row,batch=2,path="right.ts",uses=[],next="bendRightRender")],
                  preserved_methods=[])
    dialog = RenameReport(report, None)
    dialog.search.setText("CONSUMER")
    assert dialog.proxy.rowCount() == 1 and "left.ts" in dialog.details.toPlainText()
    dialog.group.setCurrentIndex(2)
    assert dialog.proxy.rowCount() == 0
    dialog.search.clear()
    assert dialog.proxy.rowCount() == 1 and "bendRightRender" in dialog.details.toPlainText()
    dialog.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
