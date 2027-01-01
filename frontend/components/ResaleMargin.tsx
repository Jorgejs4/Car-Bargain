import type { ListingListItem } from "@/lib/api";
import { fmtMoney, fmtPercent } from "@/lib/format";
import { ValueBar } from "@/components/ValueBar";

/** La cuenta de la compraventa: venta en España - compra - importación = margen bruto; menos gastos = neto. */
export function ResaleMargin({ listing }: { listing: ListingListItem }) {
  const { price, margin, net_margin: net, roi, predicted_price_es: sale } = listing;
  if (price == null) return <p className="text-sm text-muted">Sin precio, no se puede calcular el margen.</p>;

  const importCost = listing.country === "ES" ? null : listing.estimated_import_cost;
  const fees = Number(listing.text_signals?.seller_fees) || 0;
  const known = margin != null && net != null && sale != null;
  return (
    <div className="space-y-3">
      {known ? (
        <p className={`font-semibold ${net > 0 ? "text-save" : "text-muted"}`}>
          {net > 0 ? `${fmtMoney(net)} de margen neto` : net < 0 ? `Perderías ${fmtMoney(-net)}` : "Sin margen"}
          {net > 0 && roi != null && ` (${fmtPercent(roi)} de lo invertido)`}
        </p>
      ) : (
        <p className="text-sm text-muted">
          {sale == null
            ? "Sin margen calculado: hacen falta al menos 8 coches parecidos en España."
            : "Sin margen calculado: hay que comprobar antes el anuncio."}
        </p>
      )}
      {known && net > 0 && (
        <ValueBar
          parts={[
            { label: "Compra", value: price, kind: "price" },
            { label: "Importación y gastos del vendedor", value: (importCost ?? 0) + fees, kind: "cost" },
            { label: "Impuestos y gastos de reventa", value: margin - net, kind: "resale" },
            { label: "Margen neto", value: net, kind: "margin" },
          ]}
        />
      )}
      <dl className="space-y-1 text-sm">
        {sale != null && <Row label="Venta prudente en España" value={sale} />}
        <Row label="Compra" value={-price} swatch="bg-chart-price" />
        {fees > 0 && <Row label="Gastos del vendedor" value={-fees} swatch="bg-chart-cost" />}
        {importCost != null && <Row label="Importación" value={-importCost} swatch="bg-chart-cost" />}
        {known && <Row label="Margen bruto" value={margin} />}
        {known && <Row label="Impuestos y gastos de reventa" value={net - margin} swatch="bg-chart-cost/50" />}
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
