import type { Metadata } from "next";
import { fetchListings } from "@/lib/api";
import { ListingResults } from "@/components/ListingResults";
import { ListingsLayout } from "@/components/ListingsLayout";
import { EmptyState } from "@/components/ui";
import { parseFilters, profitable, type SearchParams } from "@/lib/filters";

export const metadata: Metadata = { title: "Importar a España" };
export const dynamic = "force-dynamic";

const DEFAULT_SORT = "margin-desc";

export default async function ImportarPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const filters = parseFilters(params, DEFAULT_SORT);
  const data = await fetchListings({
    ...filters,
    status: "ACTIVE",
    region: "EU",
    min_margin: profitable(filters.min_margin),
    only_clean: true,
  });

  return (
    <ListingsLayout
      mode="import"
      title="Importar a España"
      intro="Coches de otros países que dejan margen al venderlos en España, descontadas la compra y la importación."
    >
      <ListingResults
        data={data}
        basePath="/importar"
        params={params}
        defaultSort={DEFAULT_SORT}
        empty={
          <EmptyState title="Ningún coche deja margen con estos filtros">
            Quita algún filtro o vuelve más tarde: las búsquedas se repiten cuatro veces al día.
          </EmptyState>
        }
      />
    </ListingsLayout>
  );
}
