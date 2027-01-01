"""Comprobación del token que entrega el botón «Continuar con Google»."""

from dataclasses import dataclass

from google.auth.transport import requests
from google.oauth2 import id_token

from app.core.config import settings


@dataclass(frozen=True)
class GoogleIdentity:
    email: str
    # Google solo responde de que la dirección sigue siendo de esa persona en Gmail y en
    # los dominios de Workspace (`hd`); solo entonces sirve para entrar en una cuenta ya creada.
    owns_email: bool


def verify_credential(credential: str) -> GoogleIdentity:
    """Valida firma, destinatario, emisor y caducidad.

    `ValueError` o `GoogleAuthError` si el token no vale; `TransportError` (subclase de la
    segunda) si no se puede hablar con Google.
    """
    claims = id_token.verify_oauth2_token(credential, requests.Request(), settings.google_client_id)
    if not claims.get("email") or claims.get("email_verified") is not True:
        raise ValueError("La cuenta de Google no tiene un email verificado")
    email = claims["email"].strip().lower()
    return GoogleIdentity(email=email, owns_email=email.endswith("@gmail.com") or bool(claims.get("hd")))
