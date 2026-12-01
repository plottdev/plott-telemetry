import hashlib
import hmac
from time import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, SecretStr

from plott_telemetry.config import Settings

SESSION_COOKIE = "plott_telemetry_session"
SESSION_SECONDS = 7 * 24 * 60 * 60

admin_bearer = HTTPBearer(scheme_name="AdminBearer", auto_error=False)
admin_cookie = APIKeyCookie(name=SESSION_COOKIE, scheme_name="AdminSession", auto_error=False)
router = APIRouter(
    prefix="/v1/auth", tags=["auth"], responses={401: {"description": "Invalid admin credentials"}}
)


class SessionLogin(BaseModel):
    token: SecretStr


class Authenticated(BaseModel):
    authenticated: Literal[True]


def _token_matches(candidate: str, admin_token: str) -> bool:
    return bool(admin_token) and hmac.compare_digest(
        candidate.encode("utf-8", errors="surrogatepass"),
        admin_token.encode("utf-8", errors="surrogatepass"),
    )


def bearer_is_admin(credentials: HTTPAuthorizationCredentials | None, admin_token: str) -> bool:
    return credentials is not None and _token_matches(credentials.credentials, admin_token)


def unauthorized() -> HTTPException:
    return HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})


# shortcut: no per-session revocation, use a server-side session store for multiple users
def _session_signature(expiry: str, admin_token: str) -> str:
    key = hashlib.sha256(
        b"plott-telemetry:session:" + admin_token.encode("utf-8", errors="surrogatepass")
    ).digest()
    return hmac.digest(key, expiry.encode("ascii"), "sha256").hex()


def _valid_session(cookie: str, admin_token: str) -> bool:
    expiry, _, signature = cookie.partition(".")
    if len(expiry) > 16 or not expiry.isascii() or not expiry.isdecimal():
        return False
    if len(signature) != 64 or not signature.isascii():
        return False
    expected_signature = _session_signature(expiry, admin_token)
    return hmac.compare_digest(signature, expected_signature) and int(expiry) > time()


async def require_admin(
    request: Request,
    response: Response,
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(admin_bearer)],
    cookie: Annotated[str | None, Depends(admin_cookie)],
) -> None:
    settings: Settings = request.app.state.settings
    token = settings.admin_api_token
    if not (bearer_is_admin(bearer, token) or (token and cookie and _valid_session(cookie, token))):
        raise unauthorized()
    response.headers["Cache-Control"] = "no-store"


@router.post("/session", operation_id="create_session")
async def create_session(body: SessionLogin, request: Request, response: Response) -> Authenticated:
    settings: Settings = request.app.state.settings
    token = settings.admin_api_token
    if not _token_matches(body.token.get_secret_value(), token):
        raise unauthorized()

    expiry = str(int(time()) + SESSION_SECONDS)
    response.set_cookie(
        SESSION_COOKIE,
        f"{expiry}.{_session_signature(expiry, token)}",
        max_age=SESSION_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return Authenticated(authenticated=True)


@router.get("/me", dependencies=[Depends(require_admin)], operation_id="get_auth_me")
async def get_auth_me() -> Authenticated:
    return Authenticated(authenticated=True)


@router.delete(
    "/session",
    dependencies=[Depends(require_admin)],
    status_code=204,
    response_class=Response,
    operation_id="delete_session",
)
async def delete_session(request: Request, response: Response) -> None:
    settings: Settings = request.app.state.settings
    response.delete_cookie(
        SESSION_COOKIE, httponly=True, secure=settings.cookie_secure, samesite="lax", path="/"
    )
