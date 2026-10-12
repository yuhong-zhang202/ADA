"""C1 reopen extension for the frozen B RunStore event and artifact format."""
import re
import sqlite3
from pathlib import Path
from ada.state.store import RunStore


class RecoveryStore(RunStore):
    @classmethod
    def open(cls, directory, run_id):
        """Open an existing run without creating or resetting its history."""
        if not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError("invalid_run_id")
        self = cls.__new__(cls)
        self.run_id = run_id
        self.directory = Path(directory) / run_id
        if self.directory.is_symlink():
            raise ValueError("run_directory_symlink")
        database = self.directory / "state.sqlite"
        if not database.is_file() or database.is_symlink():
            raise FileNotFoundError("run_database_missing")
        self.connection = sqlite3.connect(database)
        self.connection.execute("PRAGMA busy_timeout=2000")
        return self
