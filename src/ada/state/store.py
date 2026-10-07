"""Append-only correlated events and controlled per-run artifact files."""
import json
import sqlite3
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone


class RunStore:
    def __init__(self, directory):
        self.run_id = uuid4().hex
        self.directory = Path(directory) / self.run_id
        self.directory.mkdir(parents=True, exist_ok=False)
        self.connection = sqlite3.connect(self.directory / "state.sqlite")
        self.connection.execute("CREATE TABLE events (id TEXT PRIMARY KEY, run_id TEXT, requirement_id TEXT, version TEXT, kind TEXT, time TEXT, payload TEXT)")

    def append(self, requirement, kind, payload):
        id = uuid4().hex
        self.connection.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)", (
            id, self.run_id, requirement.id, requirement.version, kind,
            datetime.now(timezone.utc).isoformat(), json.dumps(payload, sort_keys=True)))
        self.connection.commit()
        return id

    def artifact(self, id, value):
        path = self.directory / (id + ".json")
        with path.open("x") as file:
            json.dump(value, file, sort_keys=True)
        return {"artifact": path.name}

    def events(self):
        return [{"id": r[0], "kind": r[1], "payload": json.loads(r[2])}
                for r in self.connection.execute("SELECT id,kind,payload FROM events ORDER BY rowid")]

    def close(self):
        self.connection.close()
