import type { ListingListItem } from "@/lib/api";
import { fmtMoney, fmtPercent } from "@/lib/format";
import { ValueBar } from "@/components/ValueBar";

/** La cuenta de la compraventa: venta en España - compra - importación = margen. */
export function ResaleMargin({ listing }: { listing: ListingListItem }) {
  const { price, margin, roi, predicted_price_es: sale } = listing;
  if (price == null) return <p className="text-sm text-muted">Sin precio, no se puede calcular el margen.</p>;

  const importCost = listing.country === "ES" ? null : listing.estimated_import_cost;
  const known = margin != null && sale != null;
  return (
    <div className="space-y-3">
      {known ? (
        <p className={`font-semibold ${margin > 0 ? "text-save" : "text-muted"}`}>
          {margin > 0 ? `${fmtMoney(margin)} de margen` : margin < 0 ? `Perderías ${fmtMoney(-margin)}` : "Sin margen"}
          {margin > 0 && roi != null && ` (${fmtPercent(roi)} de lo invertido)`}
        </p>
      ) : (
        <p className="text-sm text-muted">
          {sale == null
            ? "Sin margen calculado: hacen falta al menos 8 coches parecidos en España."
            : "Sin margen calculado: hay que comprobar antes el anuncio."}
        </p>
      )}
      {known && margin > 0 && (
        <ValueBar
          parts={[
            { label: "Compra", value: price, kind: "price" },
            { label: "Importación", value: importCost ?? 0, kind: "cost" },
            { label: "Margen", value: margin, kind: "margin" },
          ]}
        />
      )}
      <dl className="space-y-1 text-sm">
        {sale != null && <Row label="Venta prudente en España" value={sale} />}
        <Row label="Compra" value={-price} swatch="bg-chart-price" />
        {importCost != null && <Row label="Importación" value={-importCost} swatch="bg-chart-cost" />}
      </dl>
    </div>
  );
}

function Row({ label, value, swatch }: { label: string; value: number; swatch?: string }) {
  return (
    <div className="flex items-center gap-2">
      {swatch && <span aria-hidden="true" className={`size-2.5 rounded-sm ${swatch}`} />}
      <dt className="text-muted">{label}</dt>
      <dd className="ml-auto font-semibold tabular-nums">{value < 0 ? `−${fmtMoney(-value)}` : fmtMoney(value)}</dd>
    </div>
  );
}
