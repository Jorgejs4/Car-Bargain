import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache } from "react";
import { fetchVehicleDetail, fetchVehicleHistory, fetchVehicleMarket, type MarketStats, type VehicleDetail } from "@/lib/api";
import { BackLink } from "@/components/BackLink";
import { StatusBadge } from "@/components/Badge";
import { Plate } from "@/components/Plate";
import { PriceChart } from "@/components/PriceChart";
import { DataList, DataRow, linkClass, Page, PageHeader, Panel } from "@/components/ui";
import { VehicleSpecs } from "@/components/VehicleSpecs";
import { carName, fmtKm, fmtMoney, sourceLabel, versionLabel } from "@/lib/format";

export const dynamic = "force-dynamic";

const loadVehicle = cache(async (id: string): Promise<VehicleDetail> => {
  if (!/^\d+$/.test(id)) notFound();
  try {
    return await fetchVehicleDetail(Number(id));
  } catch (error) {
    if (error instanceof Error && error.message.includes("API 404")) notFound();
    throw error;
  }
});

type Props = { params: Promise<{ id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return { title: carName(await loadVehicle((await params).id)) };
}

export default async function VehiclePage({ params }: Props) {
  const vehicle = await loadVehicle((await params).id);
  const [history, market] = await Promise.all([fetchVehicleHistory(vehicle.id), fetchVehicleMarket(vehicle.id)]);

  return (
    <Page>
      <p><BackLink /></p>
      <PageHeader title={carName(vehicle)}>{versionLabel(vehicle)}</PageHeader>

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <Panel title="Precios en el mercado"><Market market={market} /></Panel>

          <Panel title="Anuncios activos">
            {vehicle.listings.length > 0 ? (
              <ul className="divide-y divide-line">
                {vehicle.listings.map((listing) => (
                  <li key={listing.id}>
                    <Link href={`/listings/${listing.id}`} className="-mx-2 flex items-center gap-3 rounded-md px-2 py-3 hover:bg-sunken">
                      {listing.country && <Plate country={listing.country} size="sm" />}
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-semibold">{versionLabel(listing) ?? carName(listing)}</span>
                        <span className="block text-sm text-muted">{sourceLabel(listing.source)}, {fmtKm(listing.mileage)}</span>
                      </span>
                      {listing.status !== "ACTIVE" && <StatusBadge status={listing.status} />}
                      <span className="shrink-0 text-right tabular-nums">
                        <span className="block font-semibold">{fmtMoney(listing.price, listing.currency)}{listing.financed_price != null && " al contado"}</span>
                        {listing.financed_price != null && <span className="block text-sm text-muted">{fmtMoney(listing.financed_price, listing.currency)} financiado</span>}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">Ahora no hay anuncios activos.</p>
            )}
          </Panel>
          <Panel title="Historial de precios">
            {history.length > 0 ? (
              <ul className="divide-y divide-line">
                {history.map((entry) => (
                  <li key={entry.listing_id} className="space-y-3 py-5 first:pt-0 last:pb-0">
                    <Link href={`/listings/${entry.listing_id}`} className={`text-sm ${linkClass}`}>Anuncio de {sourceLabel(entry.source)}</Link>
                    <PriceChart points={entry.snapshots} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">Sin precios registrados.</p>
            )}
          </Panel>
        </div>
        <Panel title="Datos del vehículo"><VehicleSpecs vehicle={vehicle} /></Panel>
      </div>
    </Page>
  );
}

function Market({ market }: { market: MarketStats }) {
  if (!market.count) return <p className="text-sm text-muted">No hay anuncios activos con los que comparar.</p>;
  const rows: [string, number | null][] = [
    ["Mínimo", market.min_price],
    ["Una décima parte cuesta menos de", market.p10],
    ["Precio central (mediana)", market.p50],
    ["Precio medio", market.mean_price],
    ["Una décima parte cuesta más de", market.p90],
    ["Máximo", market.max_price],
  ];
  return (
    <DataList>
      {rows.map(([label, value]) => <DataRow key={label} label={label}>{fmtMoney(value, market.currency)}</DataRow>)}
      <DataRow label="Anuncios comparados">{market.count}</DataRow>
    </DataList>
  );
}
