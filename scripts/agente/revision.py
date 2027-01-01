"""Revisión de producción: web, API, oportunidades por perfil y gasto de Upstash.

Uso: python scripts/agente/revision.py
Neon no se puede leer desde aquí: el script imprime la consulta para el conector.
"""
import calendar
import json
from datetime import datetime, timezone

from comun import WEB, api_url, get

SQL_NEON = (
    "select count(*) filter (where status='ACTIVE') activos, "
    "count(*) filter (where created_at > now() - interval '24 hours') nuevos_24h, "
    "max(created_at) ultimo, max(updated_at) ultimo_actualizado, pg_database_size(current_database())/1048576 mb from listings"
)
LIMITE_UPSTASH = 500_000

api = api_url()
print(f"web {get(WEB)[0]}")
codigo, salud = get(f"{api}/health")
print(f"api {codigo} {salud.strip()[:100]}")

# Los perfiles se leen de la propia API, así uno nuevo aparece solo.
try:
    esquema = json.loads(get(f"{api}/openapi.json")[1])
    parametros = esquema["paths"]["/api/v1/listings"]["get"]["parameters"]
    perfiles = next(p for p in parametros if p["name"] == "buyer")["schema"]["anyOf"][0]["enum"]
    for perfil in perfiles:
        total = json.loads(get(f"{api}/api/v1/listings?region=EU&only_opportunities=true&page_size=1&buyer={perfil}")[1])["total"]
        print(f"oportunidades de importación ({perfil}): {total}")
except (KeyError, StopIteration, json.JSONDecodeError) as e:
    print(f"oportunidades: no se pudo leer ({e!r})")

try:
    base = "https://api.upstash.com/v2/redis"
    for db in json.loads(get(f"{base}/databases")[1]):
        usados = json.loads(get(f"{base}/stats/{db['database_id']}")[1])["total_monthly_requests"]
        ahora = datetime.now(timezone.utc)
        dias = calendar.monthrange(ahora.year, ahora.month)[1]
        pasados = ahora.day - 1 + (ahora.hour * 60 + ahora.minute) / 1440
        estimado = usados / max(pasados, 0.25) * dias
        print(f"upstash: {usados:,} comandos este mes (medido); ~{estimado:,.0f} a fin de mes (estimado), límite {LIMITE_UPSTASH:,}")
except (KeyError, TypeError, json.JSONDecodeError) as e:
    print(f"upstash: no se pudo leer ({e!r})")

print(f"neon (conector, proyecto lingering-bonus-10060629): {SQL_NEON}")
