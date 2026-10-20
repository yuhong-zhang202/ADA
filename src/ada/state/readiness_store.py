"""C3 event storage extended with durable Gate A checkpoints, no hidden resets."""
import json
import sqlite3
from pathlib import Path
from ada.state.store import RunStore


class ReadinessStore(RunStore):
    def __init__(self,directory,resume=None):
        if resume is None:
            super().__init__(directory)
            self.connection.execute('CREATE TABLE checkpoint (singleton INTEGER PRIMARY KEY, body TEXT NOT NULL)')
            self.connection.commit()
        else:
            self.directory=Path(directory)/resume
            if self.directory.is_symlink() or (self.directory/'state.sqlite').is_symlink():
                raise ValueError('unsafe_run')
            if not (self.directory/'state.sqlite').is_file(): raise ValueError('run_missing')
            self.run_id=resume
            self.connection=sqlite3.connect(self.directory/'state.sqlite')

    def save(self,state):
        self.connection.execute('INSERT OR REPLACE INTO checkpoint VALUES(1,?)',(json.dumps(state,sort_keys=True),))
        self.connection.commit()

    def load(self):
        row=self.connection.execute('SELECT body FROM checkpoint WHERE singleton=1').fetchone()
        return json.loads(row[0]) if row else None
