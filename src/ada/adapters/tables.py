"""Generic local table adapter; no benchmark names, expected answers or writes."""
import hashlib
import json
from pathlib import Path


class TableSource:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        if self.path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("source exceeds bounded input size")
        raw = self.path.read_bytes()
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError("source exceeds bounded input size")
        self.version = hashlib.sha256(raw).hexdigest()
        self.tables = json.loads(raw)
        if not isinstance(self.tables, dict) or not all(
                isinstance(name, str) and isinstance(rows, list) and all(isinstance(r, dict) for r in rows)
                for name, rows in self.tables.items()):
            raise ValueError("invalid table source")

    def rows(self, table):
        if table not in self.tables:
            raise PermissionError("table outside authorized source")
        return self.tables[table]

    def unchanged(self):
        return hashlib.sha256(self.path.read_bytes()).hexdigest() == self.version
