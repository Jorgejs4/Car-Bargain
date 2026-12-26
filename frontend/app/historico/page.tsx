import type { Metadata } from "next";
import { fetchHistoricalListings } from "@/lib/api";
import { ListingResults } from "@/components/ListingResults";
import { ListingsLayout } from "@/components/ListingsLayout";
import { EmptyState } from "@/components/ui";
import { parseFilters, type SearchParams } from "@/lib/filters";

export const metadata: Metadata = { title: "Histórico" };
export const dynamic = "force-dynamic";

const DEFAULT_SORT = "absolute_margin-desc";

export default async function HistoricoPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const data = await fetchHistoricalListings({ ...parseFilters(params, DEFAULT_SORT), page_size: 24 });

  return (
    <ListingsLayout
      mode="history"
      title="Histórico de anuncios"
      intro="Todos los anuncios vistos, también los que ya no están publicados. Un anuncio retirado no significa que el coche se vendiera."
    >
      <ListingResults
        data={data}
        basePath="/historico"
        params={params}
        defaultSort={DEFAULT_SORT}
        empty={<EmptyState title="Ningún anuncio cumple estos filtros">Quita algún filtro para ver más anuncios.</EmptyState>}
      />
    </ListingsLayout>
  );
}
