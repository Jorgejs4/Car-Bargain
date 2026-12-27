"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { deleteSavedSearch, fetchSavedSearches, setSearchAlerts, type SavedSearchItem } from "@/lib/api";
import { buttonDanger, buttonPrimary, EmptyState, linkClass, Notice, Page, PageHeader } from "@/components/ui";
import { RequireSession } from "@/components/RequireSession";
import { fmtDateTime } from "@/lib/format";

function searchHref(filters: SavedSearchItem["filters"]): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== "" && value !== false && value != null) query.set(key, String(value));
  }
  return query.size ? `/?${query}` : "/";
}

export default function SavedSearchesPage() {
  return (
    <RequireSession title="Búsquedas guardadas" reason="Las búsquedas se guardan en tu cuenta y solo las ves tú.">
      <SavedSearches />
    </RequireSession>
  );
}

function SavedSearches() {
  const [searches, setSearches] = useState<SavedSearchItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<number | null>(null);

  useEffect(() => {
    fetchSavedSearches().then(setSearches).catch(() => setError("No se pudieron cargar las búsquedas. Recarga la página dentro de unos segundos."));
  }, []);

  async function remove(id: number) {
    setError(null);
    try {
      await deleteSavedSearch(id);
      setSearches((current) => current?.filter((item) => item.id !== id) ?? null);
    } catch {
      setError("No se pudo eliminar la búsqueda. Inténtalo de nuevo.");
    }
  }

  async function toggleAlerts(id: number, notify: boolean) {
    const show = (value: boolean) =>
      setSearches((current) => current?.map((item) => (item.id === id ? { ...item, notify: value } : item)) ?? null);
    setError(null);
    setSaving(id);
    show(notify);
    try {
      await setSearchAlerts(id, notify);
    } catch {
      show(!notify);
      setError("No se pudieron cambiar los avisos. Inténtalo de nuevo.");
    } finally {
      setSaving(null);
    }
  }

  return (
    <Page width="narrow">
      <PageHeader title="Búsquedas guardadas">Abre tus filtros habituales y recibe un aviso cuando salga un coche nuevo o cambie un precio.</PageHeader>
      {error && <Notice tone="bad">{error}</Notice>}
      {!searches ? (
        !error && <EmptyState title="Cargando búsquedas…" />
      ) : searches.length === 0 ? (
        <EmptyState title="Aún no tienes búsquedas guardadas">
          Elige unos filtros en <Link href="/" className={linkClass}>Oportunidades</Link> y ponles nombre en «Guardar esta búsqueda».
        </EmptyState>
      ) : (
        <ul className="divide-y divide-line rounded-lg bg-surface px-5">
          {searches.map((search) => (
            <li key={search.id} className="flex flex-wrap items-center justify-between gap-4 py-4">
              <div className="min-w-0">
                <h2 className="font-semibold wrap-break-word">{search.name}</h2>
                <p className="text-sm text-muted">Guardada el {fmtDateTime(search.updated_at)}</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="mr-2 flex min-h-10 items-center gap-3 text-sm">
                  <input type="checkbox" className="size-5 accent-primary" checked={search.notify} disabled={saving === search.id} aria-label={`Avisarme de «${search.name}»`} onChange={(e) => void toggleAlerts(search.id, e.target.checked)} />
                  Avisarme
                </label>
                <Link href={searchHref(search.filters)} className={buttonPrimary}>Abrir</Link>
                <button type="button" onClick={() => remove(search.id)} className={buttonDanger}>Eliminar</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
