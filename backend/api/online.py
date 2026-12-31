"""PackVision as a public website. The normal app on one computer does not use this file.

The website works on temporary copies of people's data, because its own files are lost at every restart. The lasting copy
is elsewhere: in the visitor's own browser, or in the database of accounts for people who signed in. Signing in is
optional and needs the settings GOOGLE_CLIENT_ID and DATABASE_URL. Work is limited, so that one visitor cannot stop the
site for the others.
"""
import asyncio
import logging
import os
import re
import shutil
import sqlite3
import tempfile
from collections import OrderedDict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from threading import Lock, Timer
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import HTMLResponse

from backend.api import accounts, errors
from backend.api.app import create_app
from backend.api.jobs import JobRunner
from backend.db.accounts import Account, AccountDatabase, AccountsUnavailable
from backend.db.store import Store
from backend.db.workspace import TrackedStore
from backend.packing import cpsat
from backend.vision import markers

log = logging.getLogger("packvision")
VISITOR = "packvision_visitor"
MAX_VISITORS = 150
FORGET_AFTER_S = 24 * 3600
MAX_DATA = 15 * 1024 * 1024  # bytes one visitor can store
MAX_COPY = MAX_DATA + 2 * 1024 * 1024
MAX_JSON, MAX_PHOTO = 1024 * 1024, 11 * 1024 * 1024
MAX_WAITING = 15
SOLVER_SECONDS = 4
STUDY_SECONDS = 150
PIXELS = 13_000_000  # a 12-megapixel phone photo; larger ones need too much memory
NOT_IN_SEARCH = ("/guide.html", "/scan.html")  # empty without a packed box
FORGOTTEN = """<!doctype html><html lang="en"><meta charset="utf-8"><title>PackVision</title>
<p>Go back to PackVision, reload that page and open this again. <a href="/">Open PackVision</a></p></html>"""


@dataclass
class Visitor:
    store: TrackedStore
    demo_store: Store
    jobs: JobRunner
    used: float
    account_id: str | None = None
    saving: Lock = field(default_factory=Lock)


class OnlineJobs(JobRunner):
    after: Callable[[], object] = staticmethod(lambda: None)  # keeps a result even if nobody waits for it

    def start_study(self, store, study):
        request = study.request.model_copy(update={"time_limit_s": min(study.request.time_limit_s, SOLVER_SECONDS)})
        return super().start_study(store, study.model_copy(update={"request": request}))

    def _run(self, *args) -> None:
        super()._run(*args)
        self.after()

    def _study(self, store, job_id, study) -> None:
        clock = Timer(STUDY_SECONDS, self.stop_benchmark)  # finished cases are kept and marked as stopped early
        clock.daemon = True
        clock.start()
        try:
            super()._study(store, job_id, study)
        finally:
            clock.cancel()
        self.after()


class Visitors:
    """The temporary copies, and the way to the lasting ones."""

    def __init__(self, database: AccountDatabase | None = None, client_id: str | None = None) -> None:
        self.accounts, self.client_id = database, client_id
        self.folder = Path(tempfile.mkdtemp(prefix="packvision-"))
        self.pools = tuple(ThreadPoolExecutor(max_workers=1, thread_name_prefix=n) for n in ("packing", "study"))
        self._known: OrderedDict[str, Visitor] = OrderedDict()
        self._sessions: OrderedDict[str, Account] = OrderedDict()
        self._lock = Lock()
        self._empty, self._demo = self.folder / "empty.db", self.folder / "demo.db"
        Store(self._empty).initialize(samples=False)
        Store(self._demo).initialize()

    def find(self, key: str) -> Visitor | None:
        with self._lock:
            found = self._known.get(key)
            if found:
                found.used = monotonic()
                self._known.move_to_end(key)  # the last one used stands at the end
            return found

    def add(self, key: str, lines: Iterable[str], revision: int = 0, account_id: str | None = None,
            ) -> tuple[Visitor, bool, int]:
        """The copy, whether it was made just now, and how many records were not valid."""
        name = f"{key}-{uuid4().hex[:8]}"  # a new name every time: old work may still hold the previous files
        own, demo = TrackedStore(self.folder / f"{name}.db"), Store(self.folder / f"{name}-demo.db")
        shutil.copyfile(self._empty, own.path)
        shutil.copyfile(self._demo, demo.path)
        left_out = own.read_lines(lines, revision)
        jobs = OnlineJobs(self.folder / "none", self.pools, SOLVER_SECONDS)
        made = Visitor(own, demo, jobs, monotonic(), account_id)
        jobs.after = lambda: self.save(made)
        with self._lock:
            found = self._known.setdefault(key, made)
            if found is not made:
                self._remove(made)
                return found, False, 0
            self._tidy(made)
        return made, True, left_out

    def _tidy(self, newest: Visitor) -> None:
        now = monotonic()
        for key, old in list(self._known.items()):
            if len(self._known) <= MAX_VISITORS and now - old.used <= FORGET_AFTER_S:
                return
            if old is not newest and self.save(old):  # what an account could not save yet must stay here
                del self._known[key]
                self._remove(old)

    @staticmethod
    def _remove(old: Visitor) -> None:
        old.jobs.stop_benchmark()
        for s in (old.store, old.demo_store):
            s.path.unlink(missing_ok=True)

    def save(self, visitor: Visitor) -> bool:
        """Bring the account up to date. False if that did not work; the changes are then kept for the next try."""
        if visitor.account_id is None or not visitor.store.changed and not visitor.saving.locked():
            return True
        with visitor.saving:
            if visitor.account_id is None:
                return True  # the account was deleted meanwhile
            changes = []
            try:
                changes = visitor.store.take_changes()
                if changes:
                    self.accounts.save(visitor.account_id, changes)
                return True
            except (AccountsUnavailable, sqlite3.Error) as e:
                visitor.store.give_back(changes)
                log.error("An account could not be saved: %s", e)
                return False

    def of_account(self, account: Account) -> Visitor:
        key = f"account-{account.id}"
        if found := self.find(key):
            return found
        lines = (f"{table}\t{body}" for table, body in self.accounts.load(account.id))
        found, _, left_out = self.add(key, lines, account_id=account.id)
        if left_out:
            log.error("%s records of an account cannot be read. They stay in the database.", left_out)
        return found

    def who(self, token: str) -> Account | None:
        """Who is signed in with this session."""
        if self.accounts is None or not token:
            return None
        key = sha256(token.encode()).hexdigest()
        with self._lock:
            account = self._sessions.get(key)
        if account is None and (account := self.accounts.account(token)):
            with self._lock:
                self._sessions[key] = account
                while len(self._sessions) > 1000:
                    self._sessions.popitem(last=False)
        return account if account and account.expires_at > datetime.now(timezone.utc) else None

    @staticmethod
    def place(account: Account | None) -> str:
        """Names where data goes, without telling the page the account's id."""
        return sha256(account.id.encode()).hexdigest()[:16] if account else accounts.DEVICE

    def sign_out(self, token: str, account: Account) -> None:
        self.accounts.sign_out(token)
        with self._lock:
            self._sessions.pop(sha256(token.encode()).hexdigest(), None)
            visitor = self._known.get(f"account-{account.id}")
        if visitor:
            self.save(visitor)

    def delete_account(self, account: Account) -> None:
        self.accounts.delete(account.id)
        with self._lock:
            self._sessions = OrderedDict((k, a) for k, a in self._sessions.items() if a.id != account.id)
            visitor = self._known.pop(f"account-{account.id}", None)
        if visitor:
            with visitor.saving:
                visitor.account_id = None
            self._remove(visitor)

    def fill(self, state, text: str, revision: int) -> tuple[bool, int]:
        """Returns whether the copy was used, and how many of its records were not valid."""
        lines = text.split("\n")
        if state.account is None:
            _, made, left_out = self.add(state.visitor_key, lines, revision)
            return made, left_out
        store = state.visitor.store
        with state.visitor.saving:
            if not store.is_empty():
                return False, 0
            return True, store.read_lines(lines, note=True)

    def busy(self) -> bool:
        return any(p._work_queue.qsize() >= MAX_WAITING for p in self.pools)

    def close(self) -> None:
        for visitor in self._known.values():
            visitor.jobs.stop_benchmark()
        for pool in self.pools:
            pool.shutdown(wait=True, cancel_futures=True)
        for visitor in self._known.values():
            self.save(visitor)
        if self.accounts:
            self.accounts.close()
        shutil.rmtree(self.folder, ignore_errors=True)


class OnlineMiddleware:
    def __init__(self, app, visitors: Visitors) -> None:
        self.app, self.visitors = app, visitors
        self._turns = {"photo": asyncio.Semaphore(1), "other": asyncio.Semaphore(3)}
        self._waiting = 0

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, headers = scope["path"], Headers(scope=scope)
        cookies = _cookies(headers.get("cookie", ""))
        key = cookies.get(VISITOR, "")
        key = key if re.fullmatch(r"[0-9a-f]{32}", key) else None
        page = path == "/" or path.endswith(".html")
        fresh = page and key is None
        secure = "; Secure" if headers.get("x-forwarded-proto", "").startswith("https") else ""
        visitor: Visitor | None = None
        new_place: str | None = None

        async def reply(message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out["X-Content-Type-Options"] = "nosniff"
                out["X-Frame-Options"] = "DENY"
                out["Referrer-Policy"] = "strict-origin-when-cross-origin"  # Google checks which site asks
                if path.startswith("/api/") or path in NOT_IN_SEARCH:
                    out["X-Robots-Tag"] = "noindex"
                if path.startswith("/api/"):
                    out["Cache-Control"] = "no-store"
                if page:
                    out["Cache-Control"] = "no-cache"
                    out.append("Set-Cookie", "packvision_online=1; Path=/; SameSite=Lax")
                    here = key is not None and self.visitors.find(key) is not None
                    out.append("Set-Cookie", f"packvision_copy={'here' if here else 'needed'}; Path=/; SameSite=Lax")
                if fresh:
                    out.append("Set-Cookie", f"{VISITOR}={uuid4().hex}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800{secure}")
                if new_place:
                    out.append("Set-Cookie", f"{accounts.PLACE}={new_place}; Path=/; SameSite=Lax; Max-Age=5184000{secure}")
                if visitor and visitor.account_id:
                    out["X-PackVision-Saved"] = "yes" if await run_in_threadpool(self.visitors.save, visitor) else "no"
                elif visitor:
                    out["X-PackVision-Revision"] = str(visitor.store.revision)
            await send(message)

        async def refuse(status: int, code: str, message: str) -> None:
            await errors.body(status, code, message)(scope, receive, reply)

        if path in ("/benchmarks.html", "/docs", "/redoc", "/openapi.json") or path.startswith("/api/experiments"):
            return await refuse(404, "NOT_ONLINE", "This part of PackVision is not available online.")
        if not path.startswith("/api/") or path == "/api/health":
            return await self.app(scope, receive, reply)
        if key is None:
            return await refuse(403, "COOKIES_NEEDED", "Allow cookies for this site and reload the page. They keep your data apart from other visitors' data.")

        about_account = path == "/api/account" or path.startswith("/api/account/")
        copying = path == "/api/workspace" and scope["method"] == "PUT"
        try:
            account = await run_in_threadpool(self.visitors.who, cookies.get(accounts.SESSION, ""))
            place = self.visitors.place(account)
            if not about_account and headers.get("x-packvision-place", place) != place:
                new_place = place
                return await refuse(409, "PLACE_CHANGED", "You signed in or out since this page was opened. Reload the page.")
            if account and not about_account:
                visitor = await run_in_threadpool(self.visitors.of_account, account)
        except AccountsUnavailable:
            return await refuse(503, "ACCOUNTS_UNAVAILABLE", "Your account cannot be reached right now. Nothing was lost. Try again in a minute.")
        if not account and not about_account:
            visitor = self.visitors.find(key)
            if visitor is None and not copying:
                if headers.get("sec-fetch-mode") == "navigate":
                    return await HTMLResponse(FORGOTTEN, 409)(scope, receive, reply)
                return await refuse(409, "COPY_NEEDED", "Reload the page, so that your browser can send its saved data.")
        scope.setdefault("state", {}).update(site=self.visitors, account=account, visitor_key=key)
        if visitor:
            scope["state"]["visitor"] = visitor
        if scope["method"] in ("GET", "HEAD", "DELETE"):
            return await self._answer(scope, receive, reply, refuse)

        photo = headers.get("content-type", "").startswith("multipart/")
        length = headers.get("content-length", "")
        if not length.isdecimal() and headers.get("transfer-encoding"):
            return await refuse(411, "LENGTH_NEEDED", "The size of the upload is missing.")
        if int(length or 0) > (MAX_COPY if copying else MAX_PHOTO if photo else MAX_JSON):
            return await refuse(413, "TOO_LARGE", "The photo is larger than 10 MB." if photo else "That is too much data.")
        if visitor and sum(s.path.stat().st_size for s in (visitor.store, visitor.demo_store) if s.path.exists()) > MAX_DATA:
            return await refuse(413, "FULL", "PackVision online has no more room for you. Delete some orders first.")
        if self._waiting >= MAX_WAITING or self.visitors.busy() and not copying and not about_account:
            return await refuse(503, "BUSY", "Many people are using PackVision right now. Try again in a minute.")
        self._waiting += 1
        try:
            async with self._turns["photo" if photo or copying else "other"]:
                await self._answer(scope, receive, reply, refuse)
        finally:
            self._waiting -= 1

    async def _answer(self, scope, receive, reply, refuse) -> None:
        try:
            await self.app(scope, receive, reply)
        except AccountsUnavailable:  # raised before anything was sent
            await refuse(503, "ACCOUNTS_UNAVAILABLE", "Accounts cannot be reached right now. Nothing was lost. Try again in a minute.")


def _cookies(header: str) -> dict[str, str]:
    try:
        return {name: found.value for name, found in SimpleCookie(header).items()}
    except CookieError:
        return {}


def create_online_app() -> FastAPI:
    cpsat.WORKERS = 2
    markers.MAX_PIXELS = PIXELS
    address, client_id = (os.environ.get(n, "").strip() for n in ("DATABASE_URL", "GOOGLE_CLIENT_ID"))
    if bool(address) != bool(client_id):
        log.warning("Signing in stays off: it needs both DATABASE_URL and GOOGLE_CLIENT_ID.")
    visitors = Visitors(AccountDatabase(address), client_id) if address and client_id else Visitors()
    app = create_app(visitors.folder / "app.db", visitors.folder / "none", more_routes=(accounts.router,))
    app.state.online = True
    app.add_middleware(OnlineMiddleware, visitors=visitors)
    inner = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(running: FastAPI):
        async with inner(running) as state:
            yield state
        visitors.close()

    app.router.lifespan_context = lifespan
    return app
