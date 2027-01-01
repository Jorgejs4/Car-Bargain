from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_error_handlers
from app.api.routes.auth import router as auth_router
from app.api.routes.health import router as health_router
from app.api.routes.internal import router as internal_router
from app.api.routes.listings import router as listings_router
from app.api.routes.push import router as push_router
from app.api.routes.users import router as users_router
from app.api.routes.valuation import router as valuation_router
from app.api.routes.vehicles import router as vehicles_router
from app.core.config import settings

# `ENVIRONMENT` se puede olvidar o escribir mal; la base de datos no engaña. Sin esto,
# cualquiera podría firmar sesiones con la clave de desarrollo.
if settings.uses_remote_database:
    settings.require_own_secrets()

app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="API de detección de oportunidades de importación de vehículos Europa → España.",
)

# CORS: el frontend (Next.js en :3000) consume la API; en prod se restringe con la
# variable `cors_origins` (p.ej. https://app.tudominio.com).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_error_handlers(app)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(listings_router)
app.include_router(vehicles_router)
app.include_router(valuation_router)
app.include_router(users_router)
app.include_router(push_router)
app.include_router(internal_router)


@app.get("/", tags=["meta"])
def root() -> dict[str, str]:
    return {"app": settings.app_name, "status": "ok"}
