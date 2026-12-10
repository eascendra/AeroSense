"""Sesión del operador. La contraseña vive solo en el servidor; el navegador guarda una cookie HttpOnly."""

from __future__ import annotations

import hmac
import hashlib

from fastapi import HTTPException, Request
from pydantic import BaseModel

from app import config

COOKIE_NAME = "aerosense_session"
_TOKEN_CONTEXT = b"aerosense-operator-v1"


class LoginRequest(BaseModel):
    password: str


def session_token(password: str) -> str:
    return hmac.new(password.encode("utf-8"), _TOKEN_CONTEXT, hashlib.sha256).hexdigest()


def passwords_match(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def cookie_params(request: Request) -> dict[str, object]:
    """En HTTPS (Render) la cookie puede cruzar de Vercel al API. En local HTTP queda en el mismo sitio."""
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    secure = proto.split(",")[0].strip().lower() == "https"
    if secure:
        return {"secure": True, "samesite": "none"}
    return {"secure": False, "samesite": "lax"}


def operator_authenticated(request: Request) -> bool:
    if not config.ADMIN_PASSWORD:
        return True
    given = request.cookies.get(COOKIE_NAME, "")
    expected = session_token(config.ADMIN_PASSWORD)
    if len(given) != len(expected):
        return False
    return hmac.compare_digest(given, expected)


def require_operator(request: Request) -> None:
    if operator_authenticated(request):
        return
    raise HTTPException(status_code=401, detail="Inicia sesión para crear viajes o consultar tarifas.")
