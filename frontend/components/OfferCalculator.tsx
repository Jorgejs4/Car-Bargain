"use client";

import { useState, useSyncExternalStore } from "react";
import type { CostName, OfferTerms } from "@/lib/api";
import { fmtMoney } from "@/lib/format";
import { controlClass, Field, linkClass, Notice } from "@/components/ui";

const COST_LABELS: Record<CostName, string> = {
  transport: "Transporte",
  inspection: "ITV e inspección",
  fees: "Gestoría y tasas",
  preparation: "Puesta a punto",
  warranty: "Reserva para la garantía",
  selling: "Anuncios y cambio de titular",
};
const COST_NAMES = Object.keys(COST_LABELS) as CostName[];
const IMPORT_COSTS: CostName[] = ["transport", "inspection", "fees"];

// Los gastos propios se recuerdan en este navegador: quien compra suele tener los suyos.
// El transporte depende del país de origen.
const STORAGE_KEY = "carbargains_costs";
const CHANGE_EVENT = "carbargains:costs";

function subscribe(onChange: () => void) {
  window.addEventListener(CHANGE_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGE_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

function parseStored(raw: string): Record<string, string> {
  try {
    return JSON.parse(raw) ?? {};
  } catch {
    return {};
  }
}

const toNumber = (text: string): number | null => {
  const value = Number(text.replace(",", "."));
  return text.trim() !== "" && Number.isFinite(value) && value >= 0 ? value : null;
};

// Cómo vende quien vende: cambia el IVA de la reventa. Con un vendedor extranjero que
// factura en régimen general no se puede aplicar el de bienes usados (DGT V1919-23).
const REGIMES = {
  rebu: "Particular, o empresa que vende en régimen de margen",
  net: "Empresa en régimen general y compro sin su IVA (tengo NIF-IVA)",
  gross: "Empresa en régimen general y pago su IVA",
};
type Regime = keyof typeof REGIMES;

/** Cuánto se puede pagar para ganar lo que se quiere, con los gastos de cada uno. */
export function OfferCalculator({ terms, askingPrice, privateSeller = false }: {
  terms: OfferTerms;
  askingPrice: number | null;
  privateSeller?: boolean;
}) {
  const stored = parseStored(useSyncExternalStore(subscribe, () => localStorage.getItem(STORAGE_KEY) ?? "{}", () => "{}"));
  const [saleText, setSale] = useState<string | null>(null);
  const [profitText, setProfit] = useState<string | null>(null);
  const [regime, setRegime] = useState<Regime>("rebu");

  const imported = terms.country !== "ES";
  const names = COST_NAMES.filter((name) => imported || !IMPORT_COSTS.includes(name));
  const keyOf = (name: CostName) => (name === "transport" ? `transport:${terms.country}` : name);
  const costText = (name: CostName) => stored[keyOf(name)] ?? String(terms.costs[name]);

  function save(next: Record<string, string>) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    window.dispatchEvent(new Event(CHANGE_EVENT));
  }

  const sale = toNumber(saleText ?? (terms.sale_price != null ? String(Math.round(terms.sale_price)) : ""));
  const profit = toNumber(profitText ?? stored.profit ?? String(terms.target_profit));
  const costs = names.map((name) => toNumber(costText(name)));
  const fixed = costs.every((cost) => cost != null) ? costs.reduce<number>((sum, cost) => sum + (cost ?? 0), 0) : null;

  const vat = terms.vat_rate / (1 + terms.vat_rate);
  const tax = terms.registration_tax_rate;
  const originVat = privateSeller ? null : terms.origin_vat_rate;
  const chosen: Regime = originVat == null ? "rebu" : regime;
  // Lo que se paga por cada euro anunciado.
  const paid = (r: Regime) => (r === "net" ? 1 / (1 + originVat!) : 1);
  // Bienes usados: IVA solo sobre la diferencia, si la hay. Régimen general: sobre toda la venta.
  const vatDue = (r: Regime, price: number) => (r === "rebu" ? Math.max(sale! - price, 0) : sale!) * vat;
  const netFor = (r: Regime, price: number) => sale! - price * paid(r) * (1 + tax) - fixed! - vatDue(r, price);
  /** Precio anunciado más alto que deja la ganancia pedida. */
  const maxFor = (r: Regime): number | null => {
    if (sale == null || profit == null || fixed == null) return null;
    const room = sale * (1 - vat) - fixed - profit;
    if (r !== "rebu") return Math.floor(room / (paid(r) * (1 + tax)));
    const max = room / (1 + tax - vat);
    return Math.floor(max > sale ? (sale - fixed - profit) / (1 + tax) : max);
  };
  const max = maxFor(chosen);

  const edited = saleText != null || profitText != null || Object.keys(stored).length > 0;
  const input = (label: string, value: string, onChange: (value: string) => void, placeholder?: string) => (
    <Field key={label} label={label}>
      <input
        className={controlClass}
        inputMode="decimal"
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
      />
    </Field>
  );

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2">
        {input("Quiero ganar (€)", profitText ?? stored.profit ?? String(terms.target_profit), (value) => {
          setProfit(value);
          save({ ...stored, profit: value });
        })}
        {input("Lo venderé en España por (€)", saleText ?? (terms.sale_price != null ? String(Math.round(terms.sale_price)) : ""), setSale, "Tu precio de venta")}
      </div>
      {terms.sale_price == null && (
        <p className="text-sm text-muted">No hay coches comparables suficientes para dar un precio de venta fiable. Pon el que esperes tú.</p>
      )}

      {originVat != null && (
        <Field label="Cómo te lo venden">
          <select className={controlClass} value={regime} onChange={(event) => setRegime(event.target.value as Regime)}>
            {Object.entries(REGIMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </Field>
      )}

      <div aria-live="polite">
        {max == null ? (
          <p className="text-muted">Rellena la venta, la ganancia y los gastos para ver cuánto puedes pagar.</p>
        ) : max <= 0 ? (
          <Notice tone="warn">Con estos números no hay precio de compra que te deje esa ganancia.</Notice>
        ) : (
          <>
            <p className="text-sm text-muted">Paga como máximo</p>
            <p className="font-display text-4xl font-semibold tabular-nums">{fmtMoney(max)}</p>
            {askingPrice != null && (
              <p className={`mt-1 font-medium ${askingPrice <= max ? "text-save" : "text-bad"}`}>
                Piden {fmtMoney(askingPrice)}:{" "}
                {askingPrice <= max ? `te sobran ${fmtMoney(max - askingPrice)}` : `tendrían que bajar ${fmtMoney(askingPrice - max)}`}
                . A ese precio {netFor(chosen, askingPrice) >= 0 ? "ganarías" : "perderías"} {fmtMoney(Math.abs(netFor(chosen, askingPrice)))}.
              </p>
            )}
          </>
        )}
      </div>

      {originVat != null && max != null && (
        <div className="text-sm">
          <p className="mb-1 font-medium">Pregunta al vendedor cómo factura: el máximo cambia</p>
          <ul className="space-y-1">
            {(Object.keys(REGIMES) as Regime[]).map((r) => (
              <li key={r} className="flex justify-between gap-4">
                <span className={r === chosen ? "font-semibold" : "text-muted"}>{REGIMES[r]}</span>
                <span className="shrink-0 font-semibold tabular-nums">{fmtMoney(Math.max(maxFor(r)!, 0))}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <details className="text-sm">
        <summary className={linkClass}>Cambiar transporte y gastos{fixed != null && ` (${fmtMoney(fixed)})`}</summary>
        <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {names.map((name) => input(`${COST_LABELS[name]} (€)`, costText(name), (value) => save({ ...stored, [keyOf(name)]: value })))}
        </div>
      </details>
      <p className="text-sm text-muted">
        Descuenta el IVA {chosen === "rebu" ? "de la diferencia entre venta y compra" : "de toda la venta"}
        {tax > 0 && ` y el impuesto de matriculación (${(tax * 100).toLocaleString("es-ES", { maximumFractionDigits: 2 })} % de la compra)`}
        . Los gastos de partida son orientativos.
      </p>
      {edited && (
        <button type="button" className={`text-sm ${linkClass}`} onClick={() => { setSale(null); setProfit(null); setRegime("rebu"); save({}); }}>
          Volver a los valores de partida
        </button>
      )}
    </div>
  );
}
