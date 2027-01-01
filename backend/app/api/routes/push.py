"""Dispositivos que reciben los avisos de la cuenta."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import PushSubscription
from app.schemas.push import PushKeyRead, PushSubscriptionCreate, PushSubscriptionDelete
from app.services import push
from app.services.auth import get_user_key

router = APIRouter(prefix="/api/v1/users/me/push", tags=["users"])

_MAX_DEVICES = 10


@router.get("/key", response_model=PushKeyRead, summary="Clave para suscribirse")
def get_key(db: Session = Depends(get_db), user_key: str = Depends(get_user_key)) -> PushKeyRead:
    return PushKeyRead(public_key=push.public_key(db))


@router.post("/subscriptions", status_code=204, summary="Activa los avisos en este dispositivo")
def subscribe(
    payload: PushSubscriptionCreate,
    db: Session = Depends(get_db),
    user_key: str = Depends(get_user_key),
) -> None:
    if not push.is_public_endpoint(payload.endpoint):
        raise HTTPException(status_code=422, detail="Dirección de avisos no válida")
    device = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == payload.endpoint))
    if device is None:
        count = db.scalar(
            select(func.count(PushSubscription.id)).where(PushSubscription.user_key == user_key)
        )
        if count >= _MAX_DEVICES:
            raise HTTPException(status_code=409, detail="Demasiados dispositivos con avisos")
        device = PushSubscription(endpoint=payload.endpoint)
        db.add(device)
    # Un móvil compartido avisa a la última cuenta que lo activó.
    device.user_key = user_key
    device.p256dh, device.auth = payload.keys.p256dh, payload.keys.auth
    db.commit()


@router.post("/unsubscribe", status_code=204, summary="Deja de avisar a este dispositivo")
def unsubscribe(
    payload: PushSubscriptionDelete,
    db: Session = Depends(get_db),
    user_key: str = Depends(get_user_key),
) -> None:
    db.execute(
        delete(PushSubscription).where(
            PushSubscription.endpoint == payload.endpoint, PushSubscription.user_key == user_key
        )
    )
    db.commit()


@router.post("/test", summary="Manda un aviso de prueba")
def send_test(db: Session = Depends(get_db), user_key: str = Depends(get_user_key)) -> dict:
    message = {"title": "CarBargains", "body": "Los avisos funcionan en este móvil.", "url": "/preferencias"}
    return {"sent": push.send(db, user_key, message)}
