import Link from "next/link";
import type { ListingListItem } from "@/lib/api";
import { StatusBadge } from "@/components/Badge";
import { CarImage } from "@/components/CarImage";
import { FavoriteButton } from "@/components/FavoriteButton";
import { Plate } from "@/components/Plate";
import { Tag } from "@/components/ui";
import { ValueBar } from "@/components/ValueBar";
import { conditionLabel, hasSellerProblem, sellerProblems } from "@/lib/condition";
import {
  carName,
  countryName,
  fmtKm,
  fmtMoney,
  fmtPercent,
  fuelLabel,
  problemLabel,
  sourceLabel,
  transmissionLabel,
  versionLabel,
} from "@/lib/format";

export type ListingFocus = "market" | "import";

export function ListingRow({ listing, focus = "market" }: { listing: ListingListItem; focus?: ListingFocus }) {
  const name = carName(listing);
  const version = versionLabel(listing);
  const specs = [
    listing.year,
    fmtKm(listing.mileage),
    listing.fuel && fuelLabel(listing.fuel),
    listing.transmission && transmissionLabel(listing.transmission),
    listing.power_kw != null && `${Math.round(listing.power_kw)} kW`,
  ].filter(Boolean);

  return (
    <article className="relative grid gap-x-5 gap-y-4 rounded-lg bg-surface p-3 transition-shadow hover:ring-2 hover:ring-link sm:grid-cols-[13rem_minmax(0,1fr)] xl:grid-cols-[15rem_minmax(0,1fr)_17rem]">
      <CarImage
        src={listing.image_urls?.[0]}
        alt={name}
        className="aspect-[4/3] w-full rounded-md sm:row-span-2 xl:row-span-1"
      />

      <div className="flex min-w-0 flex-col gap-3 px-1 sm:px-0 sm:pt-1">
        <div className="flex items-start gap-3">
          {listing.country && <Plate country={listing.country} />}
          <div className="min-w-0 flex-1">
            <h2 className="font-display text-2xl leading-tight font-semibold">
              {/* El enlace cubre toda la fila; el botón de favorito queda por encima. */}
              <Link href={`/listings/${listing.id}`} className="after:absolute after:inset-0 after:rounded-lg">
                {name}
              </Link>
            </h2>
            {version && <p className="line-clamp-1 text-sm text-muted" title={version}>{version}</p>}
          </div>
          <div className="relative z-10"><FavoriteButton listingId={listing.id} /></div>
        </div>

        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm font-medium">
          {specs.map((spec) => <li key={String(spec)}>{spec}</li>)}
        </ul>

        <Condition listing={listing} />

        <p className="mt-auto text-sm text-muted">
          {sourceLabel(listing.source)}
          {listing.country && `, ${countryName(listing.country)}`}
        </p>
      </div>

      <div className="px-1 pb-1 sm:px-0 xl:border-l xl:border-line xl:py-1 xl:pr-2 xl:pl-5">
        {focus === "import" ? <ImportValue listing={listing} /> : <MarketValue listing={listing} />}
      </div>
    </article>
  );
}

function Condition({ listing }: { listing: ListingListItem }) {
  const problem = hasSellerProblem(listing);
  const damaged = listing.photo_signals?.has_visible_damage === true;
  const label = conditionLabel(listing);
  return (
    <div className="flex flex-wrap gap-2">
      {listing.is_historical ? <Tag>Archivo histórico</Tag> : listing.status !== "ACTIVE" && <StatusBadge status={listing.status} />}
      {problem ? (
        <Tag tone="bad">Problema declarado: {sellerProblems(listing).map(problemLabel).join(", ") || "revisar el texto"}</Tag>
      ) : (
        <Tag tone={label === "sin averías declaradas" ? "good" : "info"}>{label.charAt(0).toUpperCase() + label.slice(1)}</Tag>
      )}
      {damaged && <Tag tone="warn">Posible daño en las fotos</Tag>}
      {listing.needs_review && <Tag tone="warn">Pendiente de revisar</Tag>}
    </div>
  );
}

function Price({ value, currency }: { value: number | null; currency: string | null }) {
  return <p className="font-display text-3xl leading-none font-semibold">{fmtMoney(value, currency)}</p>;
}

function MarketValue({ listing }: { listing: ListingListItem }) {
  const { price, predicted_price: value, absolute_margin: margin } = listing;
  return (
    <div className="space-y-3">
      <Price value={price} currency={listing.currency} />
      {price == null || value == null || margin == null ? (
        <p className="text-sm text-muted">Sin valoración: faltan coches comparables.</p>
      ) : margin > 0 ? (
        <div className="space-y-2">
          <p className="font-semibold text-save">
            {fmtMoney(margin)} por debajo ({fmtPercent(margin / value)})
          </p>
          <ValueBar parts={[{ label: "Precio", value: price, kind: "price" }, { label: "Margen", value: margin, kind: "margin" }]} />
          <p className="text-sm text-muted">Valor estimado: {fmtMoney(value)}</p>
        </div>
      ) : (
        <p className="text-sm text-muted">
          {margin === 0 ? "En su valor estimado" : `${fmtMoney(-margin)} por encima de su valor estimado`} ({fmtMoney(value)})
        </p>
      )}
      <ImportSummary listing={listing} />
    </div>
  );
}

function ImportSummary({ listing }: { listing: ListingListItem }) {
  if (!listing.country || listing.country === "ES" || listing.total_cost_es == null) return null;
  const margin = listing.cross_border_margin;
  return (
    <p className="border-t border-line pt-3 text-sm">
      Traído a España: <span className="font-semibold">{fmtMoney(listing.total_cost_es)}</span>
      {margin != null && margin > 0 && (
        <span className="block font-semibold text-save">{fmtMoney(margin)} de margen</span>
      )}
    </p>
  );
}

function ImportValue({ listing }: { listing: ListingListItem }) {
  const { price, total_cost_es: total, cross_border_margin: margin } = listing;
  if (price == null || total == null || margin == null) return <MarketValue listing={listing} />;
  return (
    <div className="space-y-3">
      <div>
        <p className="font-display text-3xl leading-none font-semibold text-save">{fmtMoney(margin)}</p>
        <p className="mt-1 text-sm text-muted">de margen estimado en España</p>
      </div>
      <ValueBar
        legend
        parts={[
          { label: "Compra", value: price, kind: "price" },
          { label: "Importación", value: total - price, kind: "cost" },
          { label: "Margen", value: margin, kind: "margin" },
        ]}
      />
    </div>
  );
}
