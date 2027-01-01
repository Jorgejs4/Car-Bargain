import Link from "next/link";
import type { ListingListItem } from "@/lib/api";
import { StatusBadge } from "@/components/Badge";
import { CarImage } from "@/components/CarImage";
import { FavoriteButton } from "@/components/FavoriteButton";
import { ListingPrice } from "@/components/ListingPrice";
import { Plate } from "@/components/Plate";
import { ResaleMargin } from "@/components/ResaleMargin";
import { Tag } from "@/components/ui";
import { conditionLabel, hasSellerProblem, sellerProblems } from "@/lib/condition";
import {
  carName,
  countryName,
  fmtDate,
  fmtKm,
  fmtMoney,
  fuelLabel,
  onSaleLabel,
  problemLabel,
  sourceLabel,
  transmissionLabel,
  versionLabel,
} from "@/lib/format";

export function ListingRow({ listing }: { listing: ListingListItem }) {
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
        sizes="(min-width: 1280px) 240px, (min-width: 640px) 208px, 65vw"
        className="aspect-[4/3] w-full rounded-md sm:row-span-2 xl:row-span-1"
      />

      <div className="flex min-w-0 flex-col gap-3 px-1 sm:px-0 sm:pt-1">
        <div className="flex items-start gap-3">
          {listing.country && <Plate country={listing.country} />}
          <div className="min-w-0 flex-1">
            <h2 className="font-display text-2xl leading-tight font-semibold">
              {/* El enlace cubre toda la fila; el botón de favorito queda por encima. */}
              <Link href={`/listings/${listing.id}?comprador=${listing.buyer}`} className="after:absolute after:inset-0 after:rounded-lg">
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
          {!listing.is_historical && `. ${onSaleLabel(listing)}`}
          {!listing.is_historical && listing.last_seen_at && `. Comprobado el ${fmtDate(listing.last_seen_at)}`}
        </p>
      </div>

      <div className="px-1 pb-1 sm:px-0 xl:border-l xl:border-line xl:py-1 xl:pr-2 xl:pl-5">
        <ListingPrice listing={listing} size="row" />
        {listing.price_drop != null && <p className="mt-2"><Tag tone="good">Ha bajado {fmtMoney(listing.price_drop, listing.currency)}</Tag></p>}
        {!listing.is_historical && <div className="mt-3"><ResaleMargin listing={listing} /></div>}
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
