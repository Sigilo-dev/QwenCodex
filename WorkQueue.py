"""Serial dependency queue. Only JSON observations can be reused across runs."""
from dataclasses import dataclass
from typing import Callable
from hashlib import sha256
import json
import sqlite3


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class Unit:
    key: str
    revision: str
    work: Callable[[dict], object]
    needs: tuple = ()
    reusable: bool = True


class WorkQueue:
    def __init__(self, path, scope, cancelled, progress):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path or ":memory:")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
                scope TEXT, task TEXT, version TEXT, state TEXT, result TEXT,
                PRIMARY KEY(scope,task));
            CREATE TABLE IF NOT EXISTS symbols(
                scope TEXT, id TEXT, version TEXT, contract TEXT, PRIMARY KEY(scope,id));
            CREATE TABLE IF NOT EXISTS edges(
                scope TEXT, caller TEXT, callee TEXT, PRIMARY KEY(scope,caller,callee));
        """)
        self.scope, self.cancelled, self.progress = scope, cancelled, progress
        self.reused = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def check(self):
        if self.cancelled():
            raise InterruptedError("Cancelado.")

    def run(self, units):
        pending = {u.key:u for u in units}
        if len(pending) != len(units):
            raise ValueError("Duplicate task")
        order, ready = [], set()
        while pending:
            batch = [u for u in pending.values() if ready.issuperset(u.needs)]
            if not batch:
                raise ValueError("Missing or cyclic dependency")
            for u in batch:
                order.append(pending.pop(u.key))
                ready.add(u.key)
        outputs, versions = {}, {}
        for i, u in enumerate(order, 1):
            self.check()
            inputs = {k:outputs[k] for k in u.needs}
            version = digest([u.revision, [(k,versions[k]) for k in u.needs]])
            args = self.scope, u.key, version
            cached = self.db.execute("SELECT result FROM jobs WHERE scope=? AND task=? AND version=? AND state='done'", args).fetchone() if u.reusable and all(versions[k] for k in u.needs) else None
            if cached:
                result = json.loads(cached[0])
                self.reused += 1
            else:
                self.progress(f"{i}/{len(order)} · {u.key}")
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,'running',NULL)", args)
                try:
                    result = u.work(inputs)
                    self.check()
                    encoded = json.dumps(result, ensure_ascii=False) if u.reusable else None
                except Exception:
                    with self.db:
                        self.db.execute("UPDATE jobs SET state='interrupted' WHERE scope=? AND task=? AND version=?", args)
                    raise
                with self.db:
                    self.db.execute("UPDATE jobs SET state='done',result=? WHERE scope=? AND task=? AND version=?", (encoded,*args))
            outputs[u.key] = result
            versions[u.key] = digest([version, result]) if u.reusable else None
        return outputs
