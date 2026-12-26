"use client";

import { useEffect, useState, type ReactNode } from "react";
import { fetchListings, type ListingFilters, type ListingListItem, type Page } from "@/lib/api";
import type { SearchParams } from "@/lib/filters";
import { ListingResults } from "@/components/ListingResults";
import { EmptyState } from "@/components/ui";

/** Reintenta desde el navegador cuando el servidor no ha podido leer la API. */
export function ClientListings({
  filters,
  params,
  defaultSort,
  empty,
}: {
  filters: ListingFilters;
  params: SearchParams;
  defaultSort: string;
  empty: ReactNode;
}) {
  const [data, setData] = useState<Page<ListingListItem> | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    fetchListings(filters).then(setData).catch(() => setError(true));
  }, [filters]);

  if (error) {
    return <EmptyState title="No se pudieron cargar los coches">La API no responde. Recarga la página dentro de unos segundos.</EmptyState>;
  }
  if (!data) return <EmptyState title="Cargando coches…" />;
  return <ListingResults data={data} basePath="/" params={params} defaultSort={defaultSort} empty={empty} />;
}
