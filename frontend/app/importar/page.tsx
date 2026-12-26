import type { Metadata } from "next";
import { fetchListings } from "@/lib/api";
import { ListingResults } from "@/components/ListingResults";
import { ListingsLayout } from "@/components/ListingsLayout";
import { EmptyState } from "@/components/ui";
import { parseFilters, type SearchParams } from "@/lib/filters";

export const metadata: Metadata = { title: "Importar a España" };
export const dynamic = "force-dynamic";

const DEFAULT_SORT = "cross_border-desc";

export default async function ImportarPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const data = await fetchListings({
    ...parseFilters(params, DEFAULT_SORT),
    status: "ACTIVE",
    region: "EU",
    min_cross_border_margin: 0,
    only_clean: true,
  });

  return (
    <ListingsLayout
      mode="import"
      title="Importar a España"
      intro="Coches de otros países que, sumando la compra y la importación, cuestan menos de lo que valen en España."
    >
      <ListingResults
        data={data}
        basePath="/importar"
        params={params}
        defaultSort={DEFAULT_SORT}
        focus="import"
        empty={
          <EmptyState title="Ningún coche deja margen con estos filtros">
            Quita algún filtro o vuelve más tarde: las búsquedas se repiten cuatro veces al día.
          </EmptyState>
        }
      />
    </ListingsLayout>
  );
}
