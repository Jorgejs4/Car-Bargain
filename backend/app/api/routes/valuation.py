"""Valoración de un coche metido a mano. Pública y sin escribir en la base."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_read_db
from app.schemas.valuation import ValuationRequest, ValuationResult
from app.services.manual_valuation import value_car

router = APIRouter(prefix="/api/v1/valuation", tags=["valuation"])


@router.post("", response_model=ValuationResult, summary="Valorar un coche introducido a mano")
def create_valuation(car: ValuationRequest, db: Session = Depends(get_read_db)) -> dict:
    return value_car(db, **car.model_dump())
