"""Routes of the public website for optional accounts, and for the copy that a visitor's browser keeps."""
import hashlib
from typing import Annotated

from fastapi import APIRouter, Header, Request, Response
from fastapi.responses import PlainTextResponse
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from backend.api.errors import ApiError
from backend.db.accounts import SESSION_DAYS
from backend.models import Contract

router = APIRouter(prefix="/api")
SESSION, PLACE = "packvision_session", "packvision_place"
DEVICE = "device"


class GoogleSignIn(Contract):
    credential: str = Field(min_length=1, max_length=8192)
    create: bool = True  # False for “Log in”: someone without an account is told so instead of getting an empty one


def nonce(visitor_key: str) -> str:
    """Ties Google's answer to the browser that asked, so an answer made for another browser is refused."""
    return hashlib.sha256(f"sign-in {visitor_key}".encode()).hexdigest()


def check_google(credential: str, client_id: str) -> dict:
    """Google's signature, the time, the issuer and that the answer is for this website."""
    return id_token.verify_oauth2_token(credential, GoogleRequest(), client_id, clock_skew_in_seconds=10)


def _cookies(response: Response, request: Request, session: str | None, place: str) -> None:
    secure = request.headers.get("x-forwarded-proto", "").startswith("https")
    age = SESSION_DAYS * 24 * 3600 if session else 0
    response.set_cookie(SESSION, session or "", max_age=age, httponly=True, samesite="lax", secure=secure)
    response.set_cookie(PLACE, place, max_age=age, samesite="lax", secure=secure)  # pages read this one


@router.get("/account")
def account(request: Request) -> dict:
    """Whether signing in is possible here, and who is signed in."""
    site, who = request.state.site, request.state.account
    return {"available": site.accounts is not None, "client_id": site.client_id if site.accounts else None,
            "nonce": nonce(request.state.visitor_key), "account": who and {"name": who.name, "email": who.email}}


@router.post("/account/google")
def sign_in(body: GoogleSignIn, request: Request, response: Response) -> dict:
    site = request.state.site
    if site.accounts is None:
        raise ApiError(404, "NO_ACCOUNTS", "Signing in is not available on this website.")
    try:
        person = check_google(body.credential, site.client_id)
    except TransportError as e:
        raise ApiError(503, "GOOGLE_UNREACHABLE", "Google cannot be reached right now. Try again in a minute.") from e
    except (ValueError, GoogleAuthError) as e:
        raise ApiError(401, "SIGN_IN_REFUSED", "Google's answer could not be confirmed. Try to sign in again.") from e
    if person.get("nonce") != nonce(request.state.visitor_key):
        raise ApiError(401, "SIGN_IN_REFUSED", "This sign-in was started somewhere else. Try to sign in again.")
    email = person.get("email", "")
    started = site.accounts.sign_in(person["sub"], email, person.get("name") or email or "Your account", body.create)
    if started is None:
        raise ApiError(404, "NO_ACCOUNT", f"There is no PackVision account for {email or 'this Google account'} yet.")
    token, who = started
    _cookies(response, request, token, site.place(who))
    return {"name": who.name, "email": who.email, "empty": site.accounts.is_empty(who.id)}


@router.post("/account/sign-out")
def sign_out(request: Request, response: Response) -> dict[str, bool]:
    if request.state.account:
        request.state.site.sign_out(request.cookies.get(SESSION, ""), request.state.account)
    _cookies(response, request, None, DEVICE)
    return {"signed_out": True}


@router.delete("/account")
def delete_account(request: Request, response: Response) -> dict[str, bool]:
    if request.state.account is None:
        raise ApiError(401, "NOT_SIGNED_IN", "Sign in first.")
    request.state.site.delete_account(request.state.account)
    _cookies(response, request, None, DEVICE)
    return {"deleted": True}


@router.get("/workspace", response_class=PlainTextResponse)
def workspace(request: Request) -> PlainTextResponse:
    """Everything the visitor entered, for the copy in their own browser. The demo is not part of it."""
    own = request.state.visitor.store
    revision = own.revision  # read first: the copy may be newer than its number, never older
    return PlainTextResponse("".join(own.write_lines()), headers={"X-PackVision-Copy": str(revision)})


@router.put("/workspace")
async def fill_workspace(request: Request, x_packvision_revision: Annotated[int, Header(ge=0, le=2**53)] = 0) -> dict:
    """Put the browser's copy back after the website forgot it, or copy it into an account that is still empty."""
    try:
        text = (await request.body()).decode("utf-8")
    except UnicodeDecodeError as e:
        raise ApiError(422, "INVALID_COPY", "The saved copy cannot be read.") from e
    filled, left_out = await run_in_threadpool(request.state.site.fill, request.state, text, x_packvision_revision)
    if not filled and request.state.account:
        raise ApiError(409, "ACCOUNT_NOT_EMPTY", "Your account already has data, so nothing was copied.")
    return {"filled": filled, "left_out": left_out}


