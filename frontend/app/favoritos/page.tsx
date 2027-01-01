"use client";

import Link from "next/link";
import { readRegion } from "@/lib/region";
import { useEffect, useState } from "react";
import { fetchFavorites, fetchListingDetail, type ListingDetail } from "@/lib/api";
import { ListingList } from "@/components/ListingResults";
import { EmptyState, linkClass, Page, PageHeader } from "@/components/ui";
import { RequireSession } from "@/components/RequireSession";

export default function FavoritosPage() {
  return (
    <RequireSession title="Favoritos" reason="Los favoritos se guardan en tu cuenta y solo los ves tú.">
      <Favorites />
    </RequireSession>
  );
}

function Favorites() {
  const [items, setItems] = useState<ListingDetail[] | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    fetchFavorites()
      // Un anuncio que ya no exista no debe ocultar los demás.
      .then((favorites) => Promise.allSettled(favorites.map((item) => fetchListingDetail(item.listing_id, undefined, readRegion()))))
      .then((results) => setItems(results.flatMap((result) => (result.status === "fulfilled" ? [result.value] : []))))
      .catch(() => setError(true));
  }, []);

  return (
    <Page>
      <PageHeader title="Favoritos">Los coches que has guardado para revisarlos más tarde.</PageHeader>
      {error ? (
        <EmptyState title="No se pudieron cargar los favoritos">Recarga la página dentro de unos segundos.</EmptyState>
      ) : !items ? (
        <EmptyState title="Cargando favoritos…" />
      ) : items.length === 0 ? (
        <EmptyState title="Aún no tienes favoritos">
          Pulsa la estrella de un coche para guardarlo aquí. <Link href="/" className={linkClass}>Ver oportunidades</Link>
        </EmptyState>
      ) : (
        <ListingList items={items} />
      )}
    </Page>
  );
}
