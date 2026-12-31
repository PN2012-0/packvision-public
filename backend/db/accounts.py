"""Accounts of the public website, in a Postgres database that survives restarts of the website.

Only the online version uses this file. It stores who signed in, their sessions, and their records as JSON.
"""
import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import uuid4

import psycopg

SESSION_DAYS = 60
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, google_id TEXT NOT NULL UNIQUE, email TEXT NOT NULL, name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL);
CREATE INDEX IF NOT EXISTS sessions_account ON sessions (account_id);
CREATE TABLE IF NOT EXISTS records (
    account_id TEXT NOT NULL REFERENCES accounts ON DELETE CASCADE, kind TEXT NOT NULL, id TEXT NOT NULL,
    body TEXT NOT NULL, place BIGINT GENERATED ALWAYS AS IDENTITY, PRIMARY KEY (account_id, kind, id));
"""


class AccountsUnavailable(Exception):
    """The database cannot be reached or refused the change. Nothing was changed."""


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    name: str
    expires_at: datetime


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AccountDatabase:
    def __init__(self, address: str):
        self._address = address
        self._db: psycopg.Connection | None = None
        self._lock = Lock()
        self._ready = False

    def _run[T](self, work: Callable[[psycopg.Connection], T]) -> T:
        """Everything in `work` happens, or nothing. A database that fell asleep closes connections, so try twice."""
        with self._lock:
            for last in (False, True):
                try:
                    if self._db is None:
                        # No prepared statements: they do not work through the connection pooler of hosted databases.
                        self._db = psycopg.connect(self._address, autocommit=True, connect_timeout=10,
                                                   prepare_threshold=None, tcp_user_timeout=15000)
                    with self._db.transaction():
                        if not self._ready:
                            self._db.execute(SCHEMA)
                        result = work(self._db)
                    self._ready = True
                    return result
                except psycopg.Error as e:
                    lost = isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError))
                    self._drop()
                    if last or not lost:
                        # The message of the original error can contain the address, so it is not repeated here.
                        raise AccountsUnavailable(type(e).__name__) from None
        raise AssertionError

    def _drop(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    def close(self) -> None:
        with self._lock:
            self._drop()

    def sign_in(self, google_id: str, email: str, name: str, create: bool = True) -> tuple[str, Account] | None:
        """Find the account, or make it if `create`, and start a session. Only a hash of its token is stored.

        Returns None if there is no account and none may be made.
        """
        token, expires = secrets.token_urlsafe(32), datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)

        def work(db):
            if create:
                row = db.execute(
                    "INSERT INTO accounts (id, google_id, email, name) VALUES (%s, %s, %s, %s) "
                    "ON CONFLICT (google_id) DO UPDATE SET email = excluded.email, name = excluded.name RETURNING id",
                    (uuid4().hex, google_id, email, name)).fetchone()
            else:
                row = db.execute("UPDATE accounts SET email = %s, name = %s WHERE google_id = %s RETURNING id",
                                 (email, name, google_id)).fetchone()
            if row is None:
                return None
            (account_id,) = row
            db.execute("DELETE FROM sessions WHERE expires_at < now()")
            db.execute("INSERT INTO sessions VALUES (%s, %s, %s)", (_hash(token), account_id, expires))
            return Account(account_id, email, name, expires)
        account = self._run(work)
        return (token, account) if account else None

    def account(self, token: str) -> Account | None:
        row = self._run(lambda db: db.execute(
            "SELECT a.id, a.email, a.name, s.expires_at FROM sessions s JOIN accounts a ON a.id = s.account_id "
            "WHERE s.token_hash = %s AND s.expires_at > now()", (_hash(token),)).fetchone())
        return Account(*row) if row else None

    def sign_out(self, token: str) -> None:
        self._run(lambda db: db.execute("DELETE FROM sessions WHERE token_hash = %s", (_hash(token),)))

    def delete(self, account_id: str) -> None:
        """The account, its sessions and all its records."""
        self._run(lambda db: db.execute("DELETE FROM accounts WHERE id = %s", (account_id,)))

    def is_empty(self, account_id: str) -> bool:
        return self._run(lambda db: db.execute(
            "SELECT 1 FROM records WHERE account_id = %s LIMIT 1", (account_id,)).fetchone()) is None

    def load(self, account_id: str) -> list[tuple[str, str]]:
        """Table and JSON of every record, oldest first."""
        return self._run(lambda db: db.execute(
            "SELECT kind, body FROM records WHERE account_id = %s ORDER BY place", (account_id,)).fetchall())

    def save(self, account_id: str, changes: list[tuple[str, str, str | None]]) -> None:
        gone = [(account_id, t, i) for t, i, body in changes if body is None]
        kept = [(account_id, t, i, body) for t, i, body in changes if body is not None]

        def work(db):
            with db.cursor() as c:
                if gone:
                    c.executemany("DELETE FROM records WHERE account_id = %s AND kind = %s AND id = %s", gone)
                if kept:
                    c.executemany("INSERT INTO records (account_id, kind, id, body) VALUES (%s, %s, %s, %s) "
                                  "ON CONFLICT (account_id, kind, id) DO UPDATE SET body = excluded.body", kept)
        self._run(work)
