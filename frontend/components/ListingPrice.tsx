import type { ListingListItem } from "@/lib/api";
import { fmtMoney } from "@/lib/format";

const SIZES = {
  row: { cash: "text-3xl", financed: "text-xl" },
  page: { cash: "text-5xl", financed: "text-3xl" },
};

/** Los dos precios si el anuncio los da; si solo publica uno, ese y sin etiqueta. */
export function ListingPrice({ listing, size }: { listing: ListingListItem; size: keyof typeof SIZES }) {
  const { price, financed_price: financed, currency } = listing;
  const text = SIZES[size];
  if (financed == null) return <p className={`font-display leading-none font-semibold ${text.cash}`}>{fmtMoney(price, currency)}</p>;
  return (
    <dl className="flex flex-wrap items-end gap-x-6 gap-y-2">
      <div>
        <dt className="mb-1 text-sm text-muted">Al contado</dt>
        <dd className={`font-display leading-none font-semibold ${text.cash}`}>{fmtMoney(price, currency)}</dd>
      </div>
      <div>
        <dt className="mb-1 text-sm text-muted">Financiado</dt>
        <dd className={`font-display leading-none font-semibold ${text.financed}`}>{fmtMoney(financed, currency)}</dd>
      </div>
    </dl>
  );
}
