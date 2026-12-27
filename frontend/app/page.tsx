import { fetchListings } from "@/lib/api";
import { ClientListings } from "@/components/ClientListings";
import { ListingResults } from "@/components/ListingResults";
import { ListingsLayout } from "@/components/ListingsLayout";
import { EmptyState } from "@/components/ui";
import { parseHomeFilters, type SearchParams } from "@/lib/filters";

export const dynamic = "force-dynamic";

const DEFAULT_SORT = "net_margin-desc";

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
      title="Coches para revender en España"
      intro="Anuncios activos de España y del resto de Europa. El margen neto es la venta estimada en España menos la compra, la importación, el IVA y los gastos de revenderlo."
    >
      {data ? (
        <ListingResults data={data} basePath="/" params={params} defaultSort={DEFAULT_SORT} empty={empty} />
      ) : (
        <ClientListings filters={filters} params={params} defaultSort={DEFAULT_SORT} empty={empty} />
      )}
    </ListingsLayout>
  );
}
