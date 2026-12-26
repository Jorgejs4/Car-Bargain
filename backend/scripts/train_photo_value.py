"""Entrena la nota de las fotos y la mide en coches más nuevos que los de entrenamiento.

Uso, desde `backend/`: python scripts/train_photo_value.py --api URL/api/v1 --cache CARPETA
Lee los anuncios de la API, descarga sus fotos en memoria (hasta 16 por coche) y guarda en
CARPETA solo los vectores, así que se puede interrumpir. Con --export escribe los pesos en
`app/services/photo_value.npz`; después hay que subir `PHOTO_VALUE_VERSION`.
"""

import argparse
import io
import json
import math
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import httpx
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.engines.valuation import _AUCTION_PATTERN, MarketModels, MarketRow
from app.services.listing_images import _small
from app.services.normalization import normalize_identity
from app.services.photo_value import WEIGHTS_PATH, pool_photos
from app.services.vision import _SCENES, VisionAnalyzer, load_label_vectors

_SAMPLE = 16
_RIDGE = 10.0
_MAX_RESIDUAL = 0.6  # un precio disparatado no debe mandar en el ajuste
_TRAIN_SHARE = 0.6
_AUCTION = re.compile(_AUCTION_PATTERN.replace(r"\m", r"\b").replace(r"\M", r"\b"), re.IGNORECASE)


def fetch_listings(client: httpx.Client, api: str, cache: Path) -> list[dict]:
    path = cache / "listado.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    found: dict[int, dict] = {}
    for status in ("ACTIVE", "STALE"):
        page = pages = 1
        while page <= pages:
            params = {"status": status, "page": page, "page_size": 100, "sort_by": "price"}
            data = client.get(f"{api}/listings", params=params).raise_for_status().json()
            found.update((item["id"], item) for item in data["items"])
            page, pages = page + 1, data["pages"]
    path.write_text(json.dumps(list(found.values())), encoding="utf-8")
    return list(found.values())


def encode_all(client: httpx.Client, listings: list[dict], cache: Path, threads: int) -> None:
    folder = cache / "emb"
    folder.mkdir(parents=True, exist_ok=True)
    local = threading.local()

    def photo(url: str) -> bytes | None:
        url = _small(url)
        for attempt in range(3):
            try:
                response = client.get(url)
                if response.status_code < 500 and response.status_code != 429:
                    return response.content if response.status_code == 200 else None
            except httpx.HTTPError:
                pass
            time.sleep(2 * (attempt + 1))
        return None

    def encode(listing: dict) -> None:
        target = folder / f"{listing['id']}.npz"
        if target.exists():
            return
        if not hasattr(local, "analyzer"):
            local.analyzer = VisionAnalyzer()
        urls = listing["image_urls"] or []
        if len(urls) > _SAMPLE:
            urls = [urls[i * len(urls) // _SAMPLE] for i in range(_SAMPLE)]
        photos = [(n, p) for n, p in enumerate(downloads.map(photo, urls)) if p]
        vectors = [local.analyzer.encode(io.BytesIO(p)) for _, p in photos]
        np.savez(target, v=np.array(vectors, dtype=np.float16), n=np.array([n for n, _ in photos]))

    with ThreadPoolExecutor(2 * threads) as downloads, ThreadPoolExecutor(threads) as workers:
        for done, _ in enumerate(workers.map(encode, listings), start=1):
            if done % 500 == 0:
                print(f"{done}/{len(listings)} coches", flush=True)


def load_rows(listings: list[dict]) -> list[MarketRow]:
    rows = []
    for item in listings:
        if not item["price"] or item["is_historical"] or item["status"] not in ("ACTIVE", "STALE"):
            continue
        identity = normalize_identity(brand=item["brand"], model=item["model"])
        rows.append(
            MarketRow(
                listing_id=item["id"],
                country=item["country"] or "",
                price=float(item["price"]),
                brand=identity["brand"] or "",
                model=identity["model"] or "",
                year=int(item["year"] or 0),
                km=item["mileage"],
                fuel=item["fuel"],
                transmission=item["transmission"],
                power_kw=item["power_kw"],
                has_problem=bool((item["text_signals"] or {}).get("has_problem")),
                auction=bool(_AUCTION.search(item["title"] or "")),
                active=item["status"] == "ACTIVE",
            )
        )
    return rows


def load_photos(rows: list[MarketRow], cache: Path) -> dict[int, np.ndarray]:
    scenes, vectors = list(_SCENES), load_label_vectors()["scenes"]
    pooled = {}
    for row in rows:
        path = cache / "emb" / f"{row.listing_id}.npz"
        photos = np.load(path)["v"].astype(np.float32) if path.exists() else []
        if not len(photos):
            continue
        scene = (photos @ vectors.T).argmax(1)
        value = pool_photos(
            photos[scene == scenes.index("exterior")], photos[scene == scenes.index("interior")]
        )
        if value is not None:
            pooled[row.listing_id] = value
    return pooled


def own_value(models: MarketModels, row: MarketRow) -> float | None:
    value = models.local(row).get(row.country) or models.european(row)
    return value.value if value else None


def usable(models: MarketModels, row: MarketRow) -> bool:
    return not (
        row.has_problem or row.auction or row.price < 800 or row.listing_id in models.duplicates
    )


def train(photos: np.ndarray, residuals: np.ndarray, groups: np.ndarray) -> np.ndarray:
    """Regresión ridge. Se quita la media de cada modelo para que no aprenda cuál es."""
    x = photos.copy()
    for group in set(groups):
        x[groups == group] -= x[groups == group].mean(0)
    scale = x.std(0) + 1e-6
    z, target = x / scale, residuals - residuals.mean()
    gram = z.T @ z + _RIDGE * len(z) * np.eye(z.shape[1])
    return (np.linalg.solve(gram, z.T @ target) / scale).astype(np.float32)


def errors(models: MarketModels, rows: list[MarketRow]) -> dict[int, float]:
    values = ((row, own_value(models, row)) for row in rows)
    return {r.listing_id: abs(v - r.price) / r.price for r, v in values if v}


def report(before: dict[int, float], after: dict[int, float], rows: list[MarketRow]) -> None:
    country = {row.listing_id: row.country for row in rows}
    ids = [i for i in before if i in after]
    rng = np.random.default_rng(0)
    for name, chosen in (
        ("todos", ids),
        ("España", [i for i in ids if country[i] == "ES"]),
        ("resto", [i for i in ids if country[i] != "ES"]),
    ):
        a, b = np.array([before[i] for i in chosen]), np.array([after[i] for i in chosen])
        samples = [rng.integers(0, len(a), len(a)) for _ in range(1000)]
        low, high = np.percentile([np.median(b[s]) - np.median(a[s]) for s in samples], [2.5, 97.5])
        print(
            f"  {name}: {len(a)} coches, error mediano {np.median(a):.2%} -> {np.median(b):.2%}"
            f" (cambio, IC 95 %: {low:+.2%} a {high:+.2%})"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()

    args.cache.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=30, headers={"User-Agent": "Mozilla/5.0"}) as client:
        listings = fetch_listings(client, args.api, args.cache)
        encode_all(client, listings, args.cache, args.threads)

    rows = load_rows(listings)
    models = MarketModels(rows)
    photos = load_photos(rows, args.cache)
    cars, residuals = [], []
    for row in rows:
        if row.listing_id in photos and usable(models, row) and (value := own_value(models, row)):
            cars.append(row)
            residuals.append(math.log(row.price / value))
    matrix = np.array([photos[row.listing_id] for row in cars])
    y = np.clip(residuals, -_MAX_RESIDUAL, _MAX_RESIDUAL)
    groups = np.array([f"{row.brand}|{row.model}" for row in cars])
    ids = np.array([row.listing_id for row in cars])
    print(f"{len(cars)} coches con fotos y comparables; {Counter(r.country for r in cars)}")

    def valued(weights: np.ndarray) -> MarketModels:
        return MarketModels(
            [
                replace(r, photo_value=float(photos[r.listing_id] @ weights))
                if r.listing_id in photos
                else r
                for r in rows
            ]
        )

    def check(name: str, seen: np.ndarray) -> None:
        weights = train(matrix[seen], y[seen], groups[seen])
        test = [row for row, known in zip(cars, seen, strict=True) if not known]
        with_photos = [replace(r, photo_value=float(photos[r.listing_id] @ weights)) for r in test]
        print(name)
        report(errors(models, test), errors(valued(weights), with_photos), test)

    # Se entrena con los anuncios más antiguos y se mide en los más nuevos.
    check("Anuncios más nuevos", ids < np.sort(ids)[int(len(ids) * _TRAIN_SHARE)])
    frequent = [group for group, _ in Counter(groups).most_common(10)]
    check("Modelos que no ha visto", ~np.isin(groups, frequent[::2]))

    if args.export:
        np.savez(WEIGHTS_PATH, weights=train(matrix, y, groups))
        print(f"Pesos guardados en {WEIGHTS_PATH}")


if __name__ == "__main__":
    main()
