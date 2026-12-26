"use client";

import { useEffect, useState } from "react";
import { addFavorite, fetchFavorites, removeFavorite } from "@/lib/api";

// Una lista tiene 20 botones: comparten una sola consulta de favoritos.
let favorites: Promise<Set<number>> | null = null;

function loadFavorites(): Promise<Set<number>> {
  favorites ??= fetchFavorites()
    .then((items) => new Set(items.map((item) => item.listing_id)))
    .catch((error) => {
      favorites = null;
      throw error;
    });
  return favorites;
}

export function FavoriteButton({ listingId }: { listingId: number }) {
  const [favorite, setFavorite] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    loadFavorites().then((ids) => setFavorite(ids.has(listingId))).catch(() => {});
  }, [listingId]);

  async function toggle() {
    setBusy(true);
    setFailed(false);
    try {
      if (favorite) await removeFavorite(listingId);
      else await addFavorite(listingId);
      const ids = await loadFavorites().catch(() => null);
      if (favorite) ids?.delete(listingId);
      else ids?.add(listingId);
      setFavorite(!favorite);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  const label = failed ? "No se pudo guardar. Reintentar" : favorite ? "Quitar de favoritos" : "Añadir a favoritos";
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={favorite}
      title={label}
      disabled={busy}
      onClick={toggle}
      className={`inline-flex size-10 items-center justify-center rounded-md border bg-surface transition-colors hover:bg-sunken disabled:opacity-60 ${failed ? "border-bad text-bad" : favorite ? "border-star text-star" : "border-control-line text-muted"}`}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true" className="size-5" fill={favorite ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
        <path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3l-5.5 2.9 1-6.2L3 9.6l6.2-.9z" />
      </svg>
    </button>
  );
}
