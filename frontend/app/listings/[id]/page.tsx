import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache } from "react";
import { cookies } from "next/headers";
import { parseRegion, REGION_COOKIE } from "@/lib/regions";
import {
  fetchListingDetail,
  type ListingDetail,
  type ListingEventRead,
  type ListingSnapshotRead,
  type ListingStatus,
  type MarketValue,
  type MarketWarning,
} from "@/lib/api";
import { StatusBadge } from "@/components/Badge";
import { ExpandableText } from "@/components/ExpandableText";
import { FavoriteButton } from "@/components/FavoriteButton";
import { BackLink } from "@/components/BackLink";
import { ImageCarousel } from "@/components/ImageCarousel";
import { ListingPrice } from "@/components/ListingPrice";
import { OfferCalculator } from "@/components/OfferCalculator";
import { BUYERS, parseBuyer, type Buyer } from "@/lib/buyers";
import { Plate } from "@/components/Plate";
import { PriceConfidence } from "@/components/PriceConfidence";
import { PriceChart } from "@/components/PriceChart";
import { buttonPrimary, DataList, DataRow, linkClass, Notice, Page, Panel, Tag } from "@/components/ui";
import { ResaleMargin } from "@/components/ResaleMargin";
import { conditionLabel, hasSellerProblem, sellerProblems } from "@/lib/condition";
import {
  carName,
  countryName,
  fmtDateTime,
  fmtKm,
  fmtMoney,
  fmtPercent,
  onSaleLabel,
  problemLabel,
  sellerLabel,
  sourceLabel,
  STATUS_LABELS,
  versionLabel,
} from "@/lib/format";
import { VehicleSpecs } from "@/components/VehicleSpecs";

export const dynamic = "force-dynamic";

// `generateMetadata` y la página comparten una sola petición.
const loadListing = cache(async (id: string, buyer?: Buyer, region?: string): Promise<ListingDetail> => {
  if (!/^\d+$/.test(id)) notFound();
  try {
    return await fetchListingDetail(Number(id), buyer, region);
  } catch (error) {
    if (error instanceof Error && error.message.includes("API 404")) notFound();
    throw error;
  }
});

async function chosenRegion() {
  return parseRegion((await cookies()).get(REGION_COOKIE)?.value);
}

type Props = { params: Promise<{ id: string }>; searchParams: Promise<{ comprador?: string }> };

export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
  const listing = await loadListing((await params).id, parseBuyer((await searchParams).comprador), await chosenRegion());
  return { title: `${carName(listing)}, ${fmtMoney(listing.price, listing.currency)}` };
}

export default async function ListingPage({ params, searchParams }: Props) {
  const region = await chosenRegion();
  const listing = await loadListing((await params).id, parseBuyer((await searchParams).comprador), region);
  return (
    <Page>
      <p><BackLink /></p>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(20rem,2fr)]">
        <ImageCarousel images={listing.image_urls ?? []} alt={carName(listing)} />
        <Summary listing={listing} />
      </div>
      {listing.offer && (
        <Panel title="Precio máximo de compra">
          <OfferCalculator
            key={`${listing.id}-${listing.buyer}`}
            region={region}
            terms={{ ...listing.offer, buyer: listing.buyer }}
            askingPrice={listing.price}
            privateSeller={listing.seller_type === "private"}
          />
        </Panel>
      )}
      {!listing.is_historical && <MarketSections listing={listing} />}
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <ConditionPanel listing={listing} />
          <PriceHistory snapshots={listing.snapshots} />
        </div>
        <div className="space-y-6">
          <Panel title="Datos del coche">
            {listing.vehicle ? (
              <>
                <VehicleSpecs vehicle={listing.vehicle} mileage={listing.mileage} />
                <Link href={`/vehicles/${listing.vehicle.id}`} className={`mt-4 inline-block text-sm ${linkClass}`}>Ver otros anuncios de este vehículo</Link>
              </>
            ) : (
              <p className="text-sm text-muted">Sin datos del vehículo.</p>
            )}
          </Panel>
          <Panel title="Seguimiento del anuncio">
            <Events events={listing.events} />
          </Panel>
        </div>
      </div>
      <SellerText snapshots={listing.snapshots} />
    </Page>
  );
}

function Summary({ listing }: { listing: ListingDetail }) {
  const version = versionLabel(listing);
  return (
    <section aria-label="Resumen" className="space-y-5 rounded-lg bg-surface p-5 sm:p-6">
      <div className="flex items-start gap-3">
        {listing.country && <Plate country={listing.country} />}
        <div className="min-w-0 flex-1">
          <h1 className="font-display text-4xl leading-none font-semibold">{carName(listing)}</h1>
          {version && <p className="mt-1.5 text-muted">{version}</p>}
        </div>
        <FavoriteButton listingId={listing.id} />
      </div>

      <div className="flex flex-wrap gap-2">
        {listing.is_historical ? <Tag>Archivo histórico</Tag> : <StatusBadge status={listing.status} />}
        {listing.needs_review && <Tag tone="warn">Pendiente de revisar</Tag>}
      </div>
      {listing.status !== "ACTIVE" && listing.archive_reason && <Notice tone="warn">{listing.archive_reason}. Puede que ya no esté a la venta.</Notice>}

      <div className="space-y-3">
        <ListingPrice listing={listing} size="page" />
        {listing.price_drop != null && (
          <p><Tag tone="good">Ha bajado {fmtMoney(listing.price_drop, listing.currency)} desde {fmtMoney(listing.initial_price, listing.currency)}</Tag></p>
        )}
        {!listing.is_historical && <ResaleMargin listing={listing} />}
      </div>

      <DataList>
        <DataRow label="Año">{listing.year ?? "Sin dato"}</DataRow>
        <DataRow label="Kilómetros">{fmtKm(listing.mileage)}</DataRow>
        <DataRow label="Vendedor">{listing.seller_type ? sellerLabel(listing.seller_type) : "Sin dato"}</DataRow>
        <DataRow label="Publicado en">
          {sourceLabel(listing.source)}{listing.country && `, ${countryName(listing.country)}`}
        </DataRow>
        {!listing.is_historical && <DataRow label="Tiempo a la venta">{onSaleLabel(listing)}</DataRow>}
        {listing.also_listed_in.length > 0 && (
          <DataRow label="El mismo coche, también en">
            {listing.also_listed_in.map((other, i) => (
              <span key={other.id}>
                {i > 0 && ", "}
                <Link href={`/listings/${other.id}`} className={linkClass}>{countryName(other.country)}</Link>
              </span>
            ))}
          </DataRow>
        )}
      </DataList>

      {listing.url && (
        <a href={listing.url} target="_blank" rel="noopener noreferrer" className={`${buttonPrimary} w-full`}>
          Ver anuncio en {sourceLabel(listing.source)}
        </a>
      )}
    </section>
  );
}

function Margin({ value }: { value: number }) {
  return <span className={value > 0 ? "text-save" : "text-bad"}>{value > 0 ? "+" : value < 0 ? "−" : ""}{fmtMoney(Math.abs(value))}</span>;
}

const MARKET_WARNINGS: Record<MarketWarning, string> = {
  suspicious_price:
    "El precio se aleja demasiado del de mercado, así que no cuenta como oportunidad. Suele esconder un dato erróneo, un problema no contado o una estafa: no pagues nada por adelantado sin ver el coche y sus papeles.",
  auction: "Es una subasta: el precio es la puja actual, no lo que costará el coche.",
  new_vehicle_vat:
    "Con 6.000 km o menos puede contar como vehículo nuevo y pagar el IVA en destino. Los costes no lo incluyen.",
  unregistered:
    "Está a estrenar: al revenderlo ya sería de segunda mano y su precio depende de extras que no se comparan, así que no cuenta como oportunidad.",
  unknown_co2:
    "Se desconoce el CO₂, así que el impuesto español se calcula con el tipo máximo. El coste real puede ser menor.",
  old_tax_rules: "Los impuestos de este año aún no se han revisado: se usan los últimos conocidos.",
};

function MarketSections({ listing }: { listing: ListingDetail }) {
  const analysis = listing.market_analysis;
  if (analysis?.excluded === "problem") {
    return (
      <Panel title="Valor por país">
        <Notice tone="warn">El vendedor declara una avería o un problema grave. El coche no se valora ni se usa como comparable.</Notice>
      </Panel>
    );
  }
  if (!analysis || (!analysis.europe && analysis.cheapest.length === 0)) {
    return (
      <Panel title="Valor por país">
        <p className="text-sm text-muted">
          {analysis
            ? "No hay coches comparables suficientes, así que no se estima un valor."
            : "Valoración pendiente: se calcula después de cada ronda de búsqueda."}
        </p>
      </Panel>
    );
  }

  const values = [...analysis.cheapest.map((c) => analysis.markets[c].value), analysis.europe?.value ?? 0];
  const highest = Math.max(...values);
  const breakdown = listing.import_breakdown;
  // Manda el precio de venta en España; sin él, el del país del anuncio.
  const main = ["ES", listing.country].find((code) => code && analysis.markets[code]) ?? null;
  const explained = main ? analysis.markets[main] : analysis.europe;

  return (
    <>
    {explained && <PriceConfidence key={listing.id} listingId={listing.id} country={main} market={explained} />}
    <div className="grid items-start gap-6 lg:grid-cols-2">
      <Panel title="Valor por país">
        <ul className="space-y-4">
          {analysis.cheapest.map((country) => (
            <MarketBar key={country} country={country} market={analysis.markets[country]} highest={highest} />
          ))}
          {analysis.europe && <MarketBar market={analysis.europe} highest={highest} />}
        </ul>
        {analysis.repair.cost > 0 && (
          <p className="mt-4 text-sm">Reparación estimada ({analysis.repair.damages.join(", ")}): <span className="font-semibold">{fmtMoney(analysis.repair.cost)}</span></p>
        )}
        <p className="mt-5 text-sm text-muted">
          De más barato a más caro. Son precios de anuncio ajustados al año, los kilómetros, la potencia y la versión de este coche, no precios de venta cerrada. El margen usa un precio de venta más prudente, que mejora a dos de cada tres coches parecidos, y solo se calcula cuando el error esperado es bajo.
        </p>
      </Panel>

      <Panel title="Margen bruto según el país de venta">
        <p className="mb-4 text-sm text-muted">Venta menos compra e importación, antes del IVA y los gastos de reventa.</p>
        {analysis.destinations.length > 0 ? (
          <ul className="divide-y divide-line">
            {analysis.destinations.map((d) => (
              <li key={d.country} className="flex items-start gap-3 py-3 first:pt-0">
                <Plate country={d.country} />
                <div className="min-w-0 flex-1">
                  <h3 className="font-semibold">{countryName(d.country)}</h3>
                  <p className="text-sm text-muted">
                    Venta prudente {fmtMoney(d.sale_value)}
                    {d.margin != null && `, coste total ${fmtMoney(d.total_cost)}`}
                  </p>
                </div>
                <p className="shrink-0 text-right font-semibold">
                  {d.margin != null ? <Margin value={d.margin} /> : <span className="text-sm font-normal text-muted">Impuestos<br />sin calcular</span>}
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">No hay datos suficientes para dar un precio de venta fiable en otros países.</p>
        )}
        {analysis.warnings.length > 0 && (
          <div className="mt-4 space-y-2">
            {analysis.warnings.map((warning) => <Notice key={warning} tone="warn">{MARKET_WARNINGS[warning]}</Notice>)}
          </div>
        )}
        {analysis.resale_costs && (
          <details className="mt-4 text-sm">
            <summary className={linkClass}>Desglose de los gastos de reventa en España</summary>
            <div className="mt-2">
              <DataList>
                <DataRow label="IVA de la reventa">{fmtMoney(analysis.resale_costs.vat)}</DataRow>
                {!!analysis.resale_costs.vat_refund && <DataRow label="IVA de origen que no pagas">−{fmtMoney(analysis.resale_costs.vat_refund)}</DataRow>}
                {!!analysis.resale_costs.transfer_tax && <DataRow label="ITP de la compra a un particular">{fmtMoney(analysis.resale_costs.transfer_tax)}</DataRow>}
                {!!analysis.resale_costs.income_tax && <DataRow label="IRPF de la ganancia">{fmtMoney(analysis.resale_costs.income_tax)}</DataRow>}
                <DataRow label="Puesta a punto">{fmtMoney(analysis.resale_costs.preparation)}</DataRow>
                <DataRow label="Reserva para la garantía">{fmtMoney(analysis.resale_costs.warranty)}</DataRow>
                <DataRow label="Anuncios y cambio de titular">{fmtMoney(analysis.resale_costs.selling)}</DataRow>
                <DataRow label="Total de reventa">{fmtMoney(analysis.resale_costs.total)}</DataRow>
              </DataList>
              <p className="mt-2 text-muted">Calculado para: {BUYERS[listing.buyer]}. Los gastos son orientativos.</p>
            </div>
          </details>
        )}
        {breakdown && (
          <details className="mt-4 text-sm">
            <summary className={linkClass}>Desglose del coste hasta España</summary>
            <div className="mt-2">
              <DataList>
                <DataRow label="Transporte">{fmtMoney(breakdown.transport_cost)}</DataRow>
                <DataRow label="Impuesto de matriculación">{fmtMoney(breakdown.registration_tax)}</DataRow>
                <DataRow label="ITV e inspección">{fmtMoney(breakdown.itv_inspection)}</DataRow>
                <DataRow label="Gestoría y tasas">{fmtMoney(breakdown.registration_fees)}</DataRow>
                <DataRow label="Total de importación">{fmtMoney(breakdown.total_import_cost)}</DataRow>
                {breakdown.total_cost_es - breakdown.total_import_cost > (listing.price ?? Infinity) && (
                  <DataRow label="Gastos del vendedor">{fmtMoney(breakdown.total_cost_es - breakdown.total_import_cost - listing.price!)}</DataRow>
                )}
                <DataRow label="Compra más importación">{fmtMoney(breakdown.total_cost_es)}</DataRow>
                <DataRow label="Reglas fiscales">{breakdown.rules_version}</DataRow>
              </DataList>
            </div>
          </details>
        )}
      </Panel>
    </div>
    </>
  );
}

function MarketBar({ country, market, highest }: { country?: string; market: MarketValue; highest: number }) {
  return (
    <li>
      <div className="flex items-center gap-2 text-sm">
        {country && <Plate country={country} size="sm" />}
        <span className="font-semibold">{country ? countryName(country) : "Media europea"}</span>
        <span className="text-muted">
          {market.comparables > 0 ? `${market.comparables} comparables` : "Según otros países"}{market.confidence === "medium" && ", orientativo"}
        </span>
        <span className="ml-auto font-semibold tabular-nums">{fmtMoney(market.value)}</span>
      </div>
      <div className="mt-1.5 h-2" aria-hidden="true">
        <div className={`h-full rounded-r-full ${country ? "bg-chart-price" : "bg-control-line"}`} style={{ width: `${(market.value / highest) * 100}%` }} />
      </div>
    </li>
  );
}

function ConditionPanel({ listing }: { listing: ListingDetail }) {
  const photos = listing.photo_signals;
  const signals = listing.text_signals ?? listing.condition_signals;
  const damages = (photos?.damage_types as string[] | undefined) ?? [];
  // El detector se deja uno de cada cuatro golpes: no ver nada no significa que esté bien.
  const exteriorText = photos?.has_visible_damage === true
    ? `Posible (${damages.join(", ") || "sin concretar"}). Revisa las fotos`
    : photos?.exterior_images === 0 ? "Sin fotos analizadas" : "Sin avisos. Revisa las fotos igualmente";
  const interiorImages = (photos?.interior_images as number | undefined) ?? 0;
  const interiorDamage = (photos?.interior_damage_types as string[] | undefined) ?? [];
  const keywords = (signals?.keywords_found as string[] | undefined) ?? [];
  const accidentFree = signals?.accident_free as boolean | null | undefined;
  const confidence = signals?.confidence as number | undefined;
  const problem = hasSellerProblem(listing);
  const label = conditionLabel(listing);
  const photoEffect = listing.market_analysis?.photo_effect;

  return (
    <Panel title="Estado del coche">
      <div className="space-y-4">
        {problem ? (
          <Notice tone="bad">Problema declarado: {sellerProblems(listing).map(problemLabel).join(", ") || "revisa el texto del vendedor"}.</Notice>
        ) : (
          <Notice tone={label === "sin averías declaradas" ? "good" : "info"}>
            {label.charAt(0).toUpperCase() + label.slice(1)}.
          </Notice>
        )}
        {signals && (
          <DataList>
            <DataRow label="Declarado sin accidentes">{accidentFree ? "Sí" : "No lo indica"}</DataRow>
            {confidence != null && <DataRow label="Confianza de la lectura">{fmtPercent(confidence)}</DataRow>}
            {keywords.length > 0 && <DataRow label="Expresiones encontradas">{keywords.join(", ")}</DataRow>}
          </DataList>
        )}
        <div>
          <h3 className="mb-1 font-semibold">Fotos</h3>
          {photos ? (
            <DataList>
              <DataRow label="Daño exterior">{exteriorText}</DataRow>
              <DataRow label="Interior">
                {interiorImages === 0 ? "Sin fotos analizadas" : interiorDamage.join(", ") || "Sin avisos"}
              </DataRow>
              <DataRow label="Efecto en el valor">
                {photoEffect == null
                  ? "Sin nota"
                  : `${photoEffect > 0 ? "+" : ""}${fmtPercent(photoEffect)} frente a la mediana del modelo, por el estado y el equipamiento que se ven`}
              </DataRow>
              <DataRow label="Fotos analizadas">{String(photos.analyzed_images ?? "Sin dato")}</DataRow>
            </DataList>
          ) : (
            <p className="text-sm text-muted">Las fotos de este anuncio no se han analizado.</p>
          )}
          {listing.photo_analyses.length > 0 && (
            <details className="mt-3 text-sm">
              <summary className={linkClass}>Fotos con avisos ({listing.photo_analyses.length})</summary>
              <ul className="mt-2 divide-y divide-line">
                {listing.photo_analyses.map((analysis, i) => (
                  <li key={analysis.id} className="flex justify-between gap-4 py-2">
                    <a href={analysis.image_url} target="_blank" rel="noopener noreferrer" className={linkClass}>Foto {i + 1}</a>
                    <span>
                      {analysis.label ?? "Sin resultado"}
                      {analysis.probability != null && ` (${fmtPercent(analysis.probability)})`}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      </div>
    </Panel>
  );
}

function SellerText({ snapshots }: { snapshots: ListingSnapshotRead[] }) {
  // Solo las versiones distintas: un cambio de precio repite el mismo texto.
  const versions: ListingSnapshotRead[] = [];
  for (const snapshot of [...snapshots].sort((a, b) => b.scraped_at.localeCompare(a.scraped_at))) {
    const previous = versions.at(-1);
    if (!snapshot.description && !snapshot.seller_comment) continue;
    if (previous?.description === snapshot.description && previous?.seller_comment === snapshot.seller_comment) continue;
    versions.push(snapshot);
  }
  const [latest, ...older] = versions;
  return (
    <Panel title="Descripción del vendedor">
      {latest ? <TextVersion snapshot={latest} /> : <p className="text-sm text-muted">No hay descripción guardada.</p>}
      {older.length > 0 && (
        <details className="mt-5 border-t border-line pt-4 text-sm">
          <summary className={linkClass}>Versiones anteriores ({older.length})</summary>
          <div className="mt-4 space-y-6">
            {older.map((snapshot) => (
              <article key={snapshot.id}>
                <h3 className="mb-1 font-semibold">{fmtDateTime(snapshot.scraped_at)}</h3>
                <TextVersion snapshot={snapshot} />
              </article>
            ))}
          </div>
        </details>
      )}
    </Panel>
  );
}

function TextVersion({ snapshot }: { snapshot: ListingSnapshotRead }) {
  return (
    <div className="space-y-4">
      {snapshot.description && <ExpandableText text={snapshot.description} />}
      {snapshot.seller_comment && snapshot.seller_comment !== snapshot.description && <ExpandableText text={snapshot.seller_comment} />}
    </div>
  );
}

function PriceHistory({ snapshots }: { snapshots: ListingSnapshotRead[] }) {
  const ordered = [...snapshots].sort((a, b) => b.scraped_at.localeCompare(a.scraped_at));
  return (
    <Panel title="Historial de precio">
      <PriceChart points={snapshots.map(({ scraped_at, price }) => ({ scraped_at, price }))} />
      {ordered.length > 1 && (
        <details className="mt-4 text-sm">
          <summary className={linkClass}>Ver los {ordered.length} registros</summary>
          <div className="mt-3 max-h-72 overflow-auto">
            <table className="w-full text-left tabular-nums">
              <thead className="text-muted">
                <tr><th className="py-1.5 font-medium">Fecha</th><th className="py-1.5 text-right font-medium">Precio</th><th className="py-1.5 text-right font-medium">Kilómetros</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {ordered.map((s) => (
                  <tr key={s.id}>
                    <td className="py-1.5">{fmtDateTime(s.scraped_at)}</td>
                    <td className="py-1.5 text-right font-semibold">{fmtMoney(s.price, s.currency)}</td>
                    <td className="py-1.5 text-right">{fmtKm(s.mileage)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </Panel>
  );
}

const EVENT_LABELS: Record<string, string> = {
  LISTED: "Visto por primera vez",
  PRICE_CHANGED: "Cambio de precio",
  DESCRIPTION_CHANGED: "Cambio en el texto",
  MILEAGE_CHANGED: "Cambio de kilometraje",
  STATUS_CHANGED: "Cambio de estado",
  REMOVED: "Retirado de la fuente",
  REAPPEARED: "Publicado de nuevo",
};

function eventValue(value: Record<string, unknown> | null): string | null {
  if (value?.price != null) return fmtMoney(Number(value.price));
  if (value?.mileage != null) return fmtKm(Number(value.mileage));
  if (typeof value?.status === "string") return STATUS_LABELS[value.status as ListingStatus] ?? value.status;
  return null;
}

function Events({ events }: { events: ListingEventRead[] }) {
  if (!events.length) return <p className="text-sm text-muted">Sin cambios registrados.</p>;
  return (
    <ul className="max-h-80 divide-y divide-line overflow-auto text-sm">
      {[...events].sort((a, b) => b.event_timestamp.localeCompare(a.event_timestamp)).map((event) => {
        const before = eventValue(event.old_value);
        const after = eventValue(event.new_value);
        return (
          <li key={event.id} className="flex items-baseline justify-between gap-4 py-2.5">
            <div>
              <p className="font-semibold">{EVENT_LABELS[event.event_type] ?? event.event_type}</p>
              {after && <p className="text-muted">{before ? `De ${before} a ${after}` : after}</p>}
            </div>
            <time dateTime={event.event_timestamp} className="shrink-0 text-muted">{fmtDateTime(event.event_timestamp)}</time>
          </li>
        );
      })}
    </ul>
  );
}
