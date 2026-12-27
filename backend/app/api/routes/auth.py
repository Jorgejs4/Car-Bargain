from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import User
from app.schemas import AuthResponse, LoginRequest, RegisterRequest, UserRead
from app.services.auth import (
    create_access_token,
    find_user,
    get_current_user,
    hash_password,
    normalize_email,
    verify_password,
)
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


@router.get("/me", response_model=UserRead)
def me(user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.model_validate(user)
