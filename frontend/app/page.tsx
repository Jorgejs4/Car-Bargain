import { fetchListings } from "@/lib/api";
import { ClientListings } from "@/components/ClientListings";
import { ListingResults } from "@/components/ListingResults";
import { ListingsLayout } from "@/components/ListingsLayout";
import { EmptyState } from "@/components/ui";
import { parseHomeFilters, type SearchParams } from "@/lib/filters";

export const dynamic = "force-dynamic";

const DEFAULT_SORT = "absolute_margin-desc";

export default async function Home({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const filters = parseHomeFilters(params);
  const data = await fetchListings(filters).catch(() => null);
  const empty = (
    <EmptyState title="Ningún coche activo cumple estos filtros">
      Amplía el precio o los kilómetros, o quita la marca de «Solo oportunidades» para ver todos los activos.
    </EmptyState>
  );

  return (
    <ListingsLayout
      mode="home"
      title="Coches por debajo de su valor"
      intro="Anuncios activos de España y otros países de Europa, comparados con coches parecidos de su propio mercado."
    >
      {data ? (
        <ListingResults data={data} basePath="/" params={params} defaultSort={DEFAULT_SORT} empty={empty} />
      ) : (
        <ClientListings filters={filters} params={params} defaultSort={DEFAULT_SORT} empty={empty} />
      )}
    </ListingsLayout>
  );
}
