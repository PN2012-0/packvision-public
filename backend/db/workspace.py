"""A store that knows what changed, and that can be written to and read from plain text.

The public website uses it to keep a copy somewhere safer than its own temporary files: in the visitor's browser, or in
the database of accounts. The text has one record per line: table, tab, JSON. Oldest records come first.
"""
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path
from threading import Lock

from pydantic import ValidationError

from backend.db.store import TABLES, Store
from backend.models import Contract

MODELS = {table: model for model, table in TABLES.items()}


class TrackedStore(Store):
    def __init__(self, path: Path):
        super().__init__(path)
        self.revision = 0  # goes up with every change
        self._changed: dict[tuple[str, str], None] = {}  # what changed since take_changes, oldest first
        self._lock = Lock()

    def insert(self, record: Contract) -> bool:
        return self._note(super().insert(record), type(record), record.id)

    def replace(self, record: Contract) -> bool:
        return self._note(super().replace(record), type(record), record.id)

    def delete(self, model: type[Contract], record_id: str) -> bool:
        return self._note(super().delete(model, record_id), model, record_id)

    def _note(self, done: bool, model: type[Contract], record_id: str) -> bool:
        if done:
            with self._lock:
                self.revision += 1
                self._changed.setdefault((TABLES[model], record_id))
        return done

    @property
    def changed(self) -> bool:
        return bool(self._changed)

    def take_changes(self) -> list[tuple[str, str, str | None]]:
        """Table, id and JSON of everything that changed; None instead of JSON if it was deleted."""
        with self._lock:
            keys, self._changed = list(self._changed), {}
        try:
            with closing(self._connect()) as db:
                rows = [(t, i, db.execute(f"SELECT body FROM {t} WHERE id = ?", (i,)).fetchone()) for t, i in keys]
        except sqlite3.Error:
            self.give_back(keys)
            raise
        return [(t, i, row[0] if row else None) for t, i, row in rows]

    def give_back(self, keys: Iterable[tuple]) -> None:
        """These changes could not be saved elsewhere, so they still count as changes."""
        with self._lock:
            self._changed = dict.fromkeys(tuple(k[:2]) for k in keys) | self._changed

    def is_empty(self) -> bool:
        with closing(self._connect()) as db:
            return not any(db.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in MODELS)

    def write_lines(self) -> Iterator[str]:
        with closing(self._connect()) as db:
            for table in MODELS:
                for (body,) in db.execute(f"SELECT body FROM {table} ORDER BY rowid"):
                    yield f"{table}\t{body}\n"

    def read_lines(self, lines: Iterable[str], revision: int = 0, note: bool = False) -> int:
        """Fill an empty store. Every record is checked like one that comes in through a form.

        Returns how many lines were left out because they are not valid. With `note` the records count as changes.
        """
        left_out, added = 0, []
        with closing(self._connect()) as db, db:
            for line in lines:
                if not line.strip():
                    continue
                table, _, body = line.partition("\t")
                try:
                    record = MODELS[table].model_validate_json(body)
                except (KeyError, ValidationError):
                    left_out += 1
                    continue
                db.execute(f"INSERT OR IGNORE INTO {table} VALUES (?, ?)", (record.id, record.model_dump_json()))
                added.append((table, record.id))
        with self._lock:
            self.revision = revision
            if note:
                self.revision += len(added)
                self._changed |= dict.fromkeys(added)
        return left_out

