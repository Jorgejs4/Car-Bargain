import Link from "next/link";
import { unstable_cache } from "next/cache";
import { cookies } from "next/headers";
import { fetchDataDate, fetchListings } from "@/lib/api";
import { ClientListings } from "@/components/ClientListings";
import { DataDate } from "@/components/DataDate";
import { ListingResults } from "@/components/ListingResults";
import { ListingsLayout } from "@/components/ListingsLayout";
import { EmptyState } from "@/components/ui";
import { parseRegion, REGION_COOKIE } from "@/lib/regions";
import { homeRegion, parseHomeFilters, regionHref, type SearchParams } from "@/lib/filters";

export const dynamic = "force-dynamic";

const DEFAULT_SORT = "net_margin-desc";

const TABS = [
  { region: "EU", label: "Importar" },
  { region: "ES", label: "Comprar en España" },
] as const;

// Una consulta por hora como mucho, para no cargar la base en cada visita.
const cachedDataDate = unstable_cache(fetchDataDate, ["data-date"], { revalidate: 3600 });

export default async function Home({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const buyerRegion = parseRegion((await cookies()).get(REGION_COOKIE)?.value);
  const filters = { ...parseHomeFilters(params), buyer_region: buyerRegion };
  const region = homeRegion(params);
  const [data, dataDate] = await Promise.all([
    fetchListings(filters).catch(() => null),
    cachedDataDate().catch(() => null),
  ]);
  const empty = (
    <EmptyState title="Ningún coche activo cumple estos filtros">
      Prueba la otra pestaña, amplía el precio o los kilómetros, o quita la marca de «Solo oportunidades» para ver todos los activos.
    </EmptyState>
  );

  return (
    <ListingsLayout
      mode="home"
      title="Coches para revender en España"
      intro="Anuncios activos de España y del resto de Europa. El margen neto es la venta estimada en España menos la compra, la importación, los impuestos de quien compra y los gastos de revenderlo."
    >
      <div className="min-w-0 space-y-4">
        <nav aria-label="Dónde comprar" className="flex gap-1">
          {TABS.map((tab) => (
            <Link
              key={tab.region}
              href={regionHref(params, tab.region)}
              aria-current={tab.region === region ? "page" : undefined}
              scroll={false}
              className={`rounded-md px-3 py-2 font-medium transition-colors ${tab.region === region ? "bg-sunken text-ink" : "text-muted hover:text-ink"}`}
            >
              {tab.label}
            </Link>
          ))}
        </nav>
        {dataDate && <DataDate {...dataDate} />}
        {data ? (
          <ListingResults data={data} basePath="/" params={params} defaultSort={DEFAULT_SORT} empty={empty} />
        ) : (
          <ClientListings key={JSON.stringify(filters)} filters={filters} params={params} defaultSort={DEFAULT_SORT} empty={empty} />
        )}
      </div>
    </ListingsLayout>
  );
}
