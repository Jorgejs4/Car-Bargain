"""Comprueba anuncios contra su ficha y, si hay etiquetas a mano, mide cuánto coinciden.

Uso (desde `backend/`): `python scripts/check_offers.py anuncios.json`
Formato: {"<id>": {"url": ..., "country": "DE", "source": "autoscout24", "label": "real"}}
`label` es opcional. Se para si el portal bloquea: no se insiste.
"""

import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.detail_text import (
    DetailBlockedError,
    fetch_listing_detail,
)
from app.services.offer_check import check_offer

_SECONDS_BETWEEN = 2.0


def main(path: str) -> int:
    ads = json.loads(Path(path).read_text(encoding="utf-8"))
    labelled = matched = 0
    for ad_id, ad in ads.items():
        try:
            detail = fetch_listing_detail(ad.get("source", "autoscout24"), ad["url"])
        except DetailBlockedError:
            print("El portal bloquea el acceso: me paro aquí.")
            break
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                print("El portal pide ir más despacio: me paro aquí.")
                break
            if exc.response.status_code not in (404, 410):
                print(ad_id, "sin respuesta:", exc.response.status_code)
                continue
            detail = None
        except httpx.HTTPError as exc:
            print(ad_id, "sin respuesta:", type(exc).__name__)
            continue
        verdict, reasons = check_offer(
            detail=detail, title=(detail or {}).get("title"), country=ad.get("country")
        )
        label = ad.get("label")
        labelled += label is not None
        matched += label == verdict
        mark = "" if label in (None, verdict) else f"  <- a mano: {label}"
        print(ad_id, verdict, ",".join(reasons), (detail or {}).get("price") or "", mark)
        time.sleep(_SECONDS_BETWEEN)
    if labelled:
        print(f"Coinciden {matched} de {labelled}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
