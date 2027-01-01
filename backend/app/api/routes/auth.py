from fastapi import APIRouter, Depends, HTTPException, status
from google.auth.exceptions import GoogleAuthError, TransportError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import User
from app.schemas import (
    AuthResponse,
    GoogleConfig,
    GoogleLoginRequest,
    LoginRequest,
    RegisterRequest,
    UserRead,
)
from app.services.auth import (
    NO_PASSWORD,
    create_access_token,
    find_user,
    get_current_user,
    hash_password,
    normalize_email,
    verify_password,
)
from app.services.google_auth import verify_credential
from app.services.rate_limit import AttemptLimiter

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

failed_logins = AttemptLimiter(limit=10, window=15 * 60)  # por cuenta
registrations = AttemptLimiter(limit=30, window=60 * 60)  # en total


def _too_many(limiter: AttemptLimiter, key: str) -> None:
    if limiter.blocked(key):
        raise HTTPException(
            status_code=429, detail="Demasiados intentos. Espera unos minutos y vuelve a probar."
        )


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    # No se envían emails, así que solo Google puede probar de quién es una dirección. Sin
    # Google configurado (desarrollo) el registro con contraseña sigue abierto.
    if settings.google_client_id:
        raise HTTPException(status_code=403, detail="Las cuentas nuevas se crean con Google")
    email = normalize_email(str(payload.email))
    if find_user(db, email) is not None:
        raise HTTPException(status_code=409, detail="Ya existe una cuenta con ese email")
    _too_many(registrations, "all")
    registrations.add("all")
    user = User(email=email, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:  # dos registros a la vez con el mismo email
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe una cuenta con ese email") from exc
    db.refresh(user)
    return AuthResponse(access_token=create_access_token(user), user=UserRead.model_validate(user))


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = normalize_email(str(payload.email))
    _too_many(failed_logins, email)
    user = find_user(db, email)
    if user is None or not verify_password(payload.password, user.password_hash):
        failed_logins.add(email)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email o contraseña incorrectos")
    failed_logins.clear(email)
    return AuthResponse(access_token=create_access_token(user), user=UserRead.model_validate(user))


@router.get("/google", response_model=GoogleConfig)
def google_config() -> GoogleConfig:
    return GoogleConfig(client_id=settings.google_client_id or None)


@router.post("/google", response_model=AuthResponse)
def google_login(payload: GoogleLoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    if not settings.google_client_id:
        raise HTTPException(status_code=404, detail="El acceso con Google no está activado")
    try:
        identity = verify_credential(payload.credential)
    except TransportError as exc:
        raise HTTPException(status_code=503, detail="Google no responde. Inténtalo de nuevo.") from exc
    except (ValueError, GoogleAuthError) as exc:
        raise HTTPException(status_code=401, detail="Google no ha confirmado tu identidad") from exc

    user = find_user(db, identity.email)
    if user is not None:
        if not identity.owns_email:
            raise HTTPException(status_code=409, detail="Ya hay una cuenta con este email: entra con tu contraseña")
        # La contraseña pudo ponerla otra persona antes de que llegara quien tiene el correo.
        if user.password_hash != NO_PASSWORD:
            user.password_hash = NO_PASSWORD
            db.commit()
    else:
        if len(identity.email) > 64:  # límite de `user_key`, como en el registro
            raise HTTPException(status_code=422, detail="El email es demasiado largo")
        _too_many(registrations, "all")
        registrations.add("all")
        user = User(email=identity.email, password_hash=NO_PASSWORD)
        db.add(user)
        try:
            db.commit()
        except IntegrityError:  # dos entradas a la vez con la misma cuenta
            db.rollback()
            user = find_user(db, identity.email)
        else:
            db.refresh(user)
    return AuthResponse(access_token=create_access_token(user, via_google=True), user=UserRead.model_validate(user))


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.model_validate(user)
