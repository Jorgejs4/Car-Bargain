"use client";

import { useState, type PointerEvent } from "react";
import { fmtDate, fmtDateTime, fmtMoney } from "@/lib/format";

interface PricePoint {
  scraped_at: string;
  price: number | null;
}

/** Evolución del precio. El precio se mantiene hasta el siguiente cambio, por eso va en escalones. */
export function PriceChart({ points }: { points: PricePoint[] }) {
  const [active, setActive] = useState<number | null>(null);
  const data = points
    .filter((point): point is { scraped_at: string; price: number } => point.price != null)
    .map((point) => ({ at: point.scraped_at, time: new Date(point.scraped_at).getTime(), price: point.price }))
    .sort((a, b) => a.time - b.time);

  if (!data.length) return <p className="text-sm text-muted">Sin precios registrados.</p>;

  const prices = data.map((point) => point.price);
  const [min, max] = [Math.min(...prices), Math.max(...prices)];
  const first = data[0];
  const last = data[data.length - 1];
  if (min === max) {
    return <p className="text-sm text-muted">Sin cambios desde el {fmtDate(first.at)}: {fmtMoney(max)}.</p>;
  }

  const x = (time: number) => ((time - first.time) / (last.time - first.time || 1)) * 100;
  const y = (price: number) => 8 + ((max - price) / (max - min)) * 84;
  const path = data
    .map((point, i) => (i === 0 ? `M${x(point.time)} ${y(point.price)}` : `H${x(point.time)}V${y(point.price)}`))
    .join("");
  // Si todo pasó el mismo día, la fecha sola no distingue los extremos.
  const fmtEnd = fmtDate(first.at) === fmtDate(last.at) ? fmtDateTime : fmtDate;
  const shown = active == null ? null : data[active];

  function track(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const position = ((event.clientX - box.left) / box.width) * 100;
    let nearest = 0;
    data.forEach((point, i) => {
      if (Math.abs(x(point.time) - position) < Math.abs(x(data[nearest].time) - position)) nearest = i;
    });
    setActive(nearest);
  }

  return (
    <figure>
      <figcaption className="mb-2 min-h-6 text-sm">
        {shown ? (
          <><span className="font-semibold">{fmtMoney(shown.price)}</span> <span className="text-muted">{fmtDateTime(shown.at)}</span></>
        ) : (
          <><span className="font-semibold">{fmtMoney(last.price)}</span> <span className="text-muted">último precio, antes {fmtMoney(first.price)}</span></>
        )}
      </figcaption>
      <div className="flex gap-3">
        <div className="relative w-16 shrink-0 text-right text-sm text-muted tabular-nums" aria-hidden="true">
          <span className="absolute right-0 -translate-y-1/2" style={{ top: `${y(max)}%` }}>{fmtMoney(max)}</span>
          <span className="absolute right-0 -translate-y-1/2" style={{ top: `${y(min)}%` }}>{fmtMoney(min)}</span>
        </div>
        <div className="relative h-40 min-w-0 flex-1 touch-pan-y" onPointerMove={track} onPointerLeave={() => setActive(null)}>
          <svg
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            role="img"
            aria-label={`Precio entre ${fmtMoney(min)} y ${fmtMoney(max)}; último, ${fmtMoney(last.price)}`}
            className="size-full overflow-visible"
          >
            {[max, min].map((price) => (
              <line key={price} x1="0" x2="100" y1={y(price)} y2={y(price)} className="stroke-line" vectorEffect="non-scaling-stroke" />
            ))}
            {shown && <line x1={x(shown.time)} x2={x(shown.time)} y1="0" y2="100" className="stroke-muted" vectorEffect="non-scaling-stroke" />}
            <path d={path} fill="none" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" className="stroke-chart-price" />
          </svg>
          {(() => {
            const mark = shown ?? last;
            return (
              <span
                aria-hidden="true"
                className="pointer-events-none absolute size-3 -translate-1/2 rounded-full bg-chart-price ring-2 ring-surface"
                style={{ left: `${x(mark.time)}%`, top: `${y(mark.price)}%` }}
              />
            );
          })()}
        </div>
      </div>
      <div className="mt-2 flex justify-between pl-19 text-sm text-muted" aria-hidden="true">
        <span>{fmtEnd(first.at)}</span>
        <span>{fmtEnd(last.at)}</span>
      </div>
    </figure>
  );
}
