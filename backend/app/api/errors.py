"""Datos imposibles en una petición: 422 en vez de 500.

No hay límites campo a campo: quien sabe qué cabe en cada columna es la base de datos,
así que se traduce su rechazo. Vale también para los parámetros que se añadan después.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

logger = logging.getLogger(__name__)


def _invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # Sin `input`: puede no caber en JSON (NaN, infinito) y puede ser una contraseña.
    detail = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


def _unstorable_value(request: Request, exc: Exception) -> JSONResponse:
    # Se deja la traza: un DataError también podría venir de un fallo nuestro.
    logger.warning("Valor rechazado en %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse({"detail": "Valor fuera de rango o con caracteres no válidos"}, status_code=422)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(DataError, _unstorable_value)
    # Medio carácter suelto (\ud800): el texto no se puede enviar a la base.
    app.add_exception_handler(UnicodeEncodeError, _unstorable_value)
