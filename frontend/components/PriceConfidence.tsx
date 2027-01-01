"use client";

import Link from "next/link";
import { useState } from "react";
import { fetchComparables, type Comparables, type MarketValue } from "@/lib/api";
import { countryName, fmtKm, fmtMoney, sellerLabel } from "@/lib/format";
import { buttonSecondary, linkClass, Notice, Panel, Tag, type Tone } from "@/components/ui";

const LEVELS: Record<"high" | "medium" | "low", { tone: Tone; label: string; meaning: string }> = {
  high: { tone: "good", label: "Confianza alta", meaning: "Hay datos suficientes y coinciden bien." },
  medium: { tone: "info", label: "Confianza media", meaning: "Sirve para calcular el margen, con más margen de error." },
  low: { tone: "warn", label: "Confianza baja", meaning: "Tómalo solo como orientación: no se calcula margen con él." },
};

/** Cuánto fiarse del precio en un mercado y con qué coches se ha comparado. */
export function PriceConfidence({ listingId, country, market }: { listingId: number; country: string | null; market: MarketValue }) {
  const [data, setData] = useState<Comparables | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  const level = LEVELS[market.sale_value == null ? "low" : market.confidence];
  const where = country ? `en ${countryName(country)}` : "en Europa";
  // El mercado del precio que se explica, primero.
  const markets = Object.entries(data?.markets ?? {}).sort(
    ([a], [b]) => Number(b === country) - Number(a === country) || countryName(a).localeCompare(countryName(b)),
  );

  async function load() {
    setState("loading");
    try {
      setData(await fetchComparables(listingId));
      setState("idle");
    } catch {
      setState("error");
    }
  }

  return (
    <Panel title="Cuánto fiarte de este precio">
      <div className="space-y-3 text-sm">
        <p className="flex flex-wrap items-center gap-2">
          <Tag tone={level.tone}>{level.label}</Tag>
          <span>
            Valor {where}: <span className="font-semibold">{fmtMoney(market.value)}</span>
            {market.comparables > 0 ? `, con ${market.comparables} coches parecidos.` : ", deducido de otros países porque aquí no hay coches parecidos."}
          </span>
        </p>
        <p className="text-muted">{level.meaning}</p>
        {!data && (
          <button type="button" className={buttonSecondary} onClick={load} disabled={state === "loading"}>
            {state === "loading" ? "Cargando…" : "Ver con qué coches se ha comparado"}
          </button>
        )}
        {state === "error" && <Notice tone="bad">No se han podido cargar los coches. Vuelve a intentarlo.</Notice>}
        {data && markets.length === 0 && <p className="text-muted">Este anuncio ya no se compara: lleva tiempo sin verse o le faltan datos.</p>}
        {data && markets.length > 0 && (
          <>
            <p className="max-w-[75ch] text-muted">
              {data.learned
                ? "El precio se aprende de todos los anuncios de este modelo, de todos los países. Estos son los más parecidos (mismo combustible, año y potencia cercanos). Confianza alta: error esperado del 9 % o menos. Para calcular margen hacen falta 8 parecidos y un error del 13 % como mucho."
                : "El precio sale de estos coches, ajustando cada uno por año, kilómetros, potencia, versión y fotos. Confianza alta: al menos 5 muy parecidos. Para calcular margen hacen falta 8 y que sus precios no discrepen mucho."}
              {" "}Abajo se ve lo que pide cada anuncio, sin ajustar.
            </p>
            {markets.map(([code, { total, cars }], index) => (
              <details key={code} open={index === 0}>
                <summary className={linkClass}>
                  {countryName(code)}: {total > cars.length ? `los ${cars.length} más parecidos de ${total}` : total === 1 ? "1 coche" : `${total} coches`}
                </summary>
                <ul className="mt-2 divide-y divide-line">
                  {cars.map((car) => (
                    <li key={car.id} className="flex items-baseline justify-between gap-4 py-2">
                      <div className="min-w-0">
                        <Link href={`/listings/${car.id}`} prefetch={false} className={`break-words ${linkClass}`}>{car.version || `Anuncio ${car.id}`}</Link>
                        <p className="text-muted">
                          {[car.year, car.mileage != null && fmtKm(car.mileage), car.seller_type && sellerLabel(car.seller_type)].filter(Boolean).join(" · ")}
                        </p>
                      </div>
                      <span className="shrink-0 font-semibold tabular-nums">{fmtMoney(car.price)}</span>
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </>
        )}
      </div>
    </Panel>
  );
}
