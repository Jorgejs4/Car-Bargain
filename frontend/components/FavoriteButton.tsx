"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { addFavorite, fetchFavorites, removeFavorite, SESSION_EVENT } from "@/lib/api";
import { loginHref, useSession } from "@/lib/session";

// Una lista tiene 20 botones: comparten una sola consulta de favoritos.
let favorites: Promise<Set<number>> | null = null;

// Al cambiar de cuenta no deben quedar los favoritos de la anterior.
if (typeof window !== "undefined") {
  const forget = () => { favorites = null; };
  window.addEventListener(SESSION_EVENT, forget);
  window.addEventListener("storage", forget);
}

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
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const session = useSession();
  const router = useRouter();
  const favorite = session === true && saved;

  useEffect(() => {
    if (!session) return;
    loadFavorites().then((ids) => setSaved(ids.has(listingId))).catch(() => {});
  }, [listingId, session]);

  async function toggle() {
    if (!session) return router.push(loginHref());
    setBusy(true);
    setFailed(false);
    try {
      if (favorite) await removeFavorite(listingId);
      else await addFavorite(listingId);
      const ids = await loadFavorites().catch(() => null);
      if (favorite) ids?.delete(listingId);
      else ids?.add(listingId);
      setSaved(!favorite);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  const label = session === false ? "Inicia sesión para guardar favoritos" : failed ? "No se pudo guardar. Reintentar" : favorite ? "Quitar de favoritos" : "Añadir a favoritos";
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
