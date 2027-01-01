"use client";

import { useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { saveRegion, useRegion } from "@/lib/region";
import type { CostName, OfferTerms } from "@/lib/api";
import { BUYERS, type Buyer } from "@/lib/buyers";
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

const percent = (ratio: number) => `${(ratio * 100).toLocaleString("es-ES", { maximumFractionDigits: 2 })} %`;

const toNumber = (text: string): number | null => {
  const value = Number(text.replace(",", "."));
  return text.trim() !== "" && Number.isFinite(value) && value >= 0 ? value : null;
};

// Un vendedor profesional extranjero puede facturar de dos formas. En régimen general no
// se puede aplicar el IVA de bienes usados al revender (DGT V1919-23).
const REGIMES = { margin: "En régimen de margen", general: "En régimen general" };
type Regime = keyof typeof REGIMES;
const SELLERS = { dealer: "Un profesional", private: "Un particular" };
type Seller = keyof typeof SELLERS;

type Scale = OfferTerms["income_tax_scale"];

function incomeTax(gain: number, scale: Scale): number {
  let tax = 0;
  let lower = 0;
  for (const [upper, rate] of scale) {
    tax += Math.max(Math.min(gain, upper ?? Infinity) - lower, 0) * rate;
    lower = upper ?? lower;
  }
  return tax;
}

/** Ganancia sujeta a IRPF que deja `left` después de pagarlo. */
function beforeTax(left: number, scale: Scale): number {
  if (left <= 0) return left;
  let lower = 0;
  let rest = left;
  for (const [upper, rate] of scale) {
    const room = ((upper ?? Infinity) - lower) * (1 - rate);
    if (rest <= room) return lower + rest / (1 - rate);
    rest -= room;
    lower = upper ?? lower;
  }
  return lower + rest;
}

/** Cuánto se puede pagar para ganar lo que se quiere, con los gastos de cada uno. */
export function OfferCalculator({ terms, askingPrice, privateSeller = false, region: fromServer }: {
  terms: OfferTerms;
  askingPrice: number | null;
  privateSeller?: boolean;
  region?: string;
}) {
  const stored = parseStored(useSyncExternalStore(subscribe, () => localStorage.getItem(STORAGE_KEY) ?? "{}", () => "{}"));
  const [saleText, setSale] = useState<string | null>(null);
  const [profitText, setProfit] = useState<string | null>(null);
  const [buyerChoice, setBuyer] = useState<Buyer | null>(null);
  const [sellerChoice, setSeller] = useState<Seller | null>(null);
  const [regimeChoice, setRegime] = useState<Regime | null>(null);

  const buyer = buyerChoice ?? terms.buyer;
  const seller = sellerChoice ?? (privateSeller ? "private" : "dealer");
  const particular = buyer === "particular";
  const router = useRouter();
  const region = useRegion(fromServer) ?? terms.region;
  const chosenRegion = terms.regions.find((r) => r.code === region);

  const imported = terms.country !== "ES";
  const names = COST_NAMES.filter(
    (name) => (imported || !IMPORT_COSTS.includes(name)) && !(particular && name === "warranty"),
  );
  const keyOf = (name: CostName) => (name === "transport" ? `transport:${terms.country}` : name);
  const costText = (name: CostName) => stored[keyOf(name)] ?? String(terms.costs[name]);

  function save(next: Record<string, string>) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    window.dispatchEvent(new Event(CHANGE_EVENT));
  }

  const sale = toNumber(saleText ?? (terms.sale_price != null ? String(Math.round(terms.sale_price)) : ""));
  const profit = toNumber(profitText ?? stored.profit ?? String(terms.target_profit));
  const costs = names.map((name) => toNumber(costText(name)));
  const fixed = costs.every((cost) => cost != null) ? costs.reduce<number>((sum, cost) => sum + (cost ?? 0), terms.seller_fees) : null;

  const vat = terms.vat_rate / (1 + terms.vat_rate);
  const originVat = !particular && seller === "dealer" ? terms.origin_vat_rate : null;
  const byPrivate = particular && seller === "private";
  const transfer = byPrivate ? (chosenRegion?.rate ?? terms.transfer_tax_rate) : 0;
  const tax = chosenRegion?.registration_tax_rate ?? terms.registration_tax_rate;
  const scale = terms.income_tax_scale;
  // La preparación no se resta de la ganancia en el IRPF.
  const preparation = toNumber(costText("preparation")) ?? 0;
  // Lo que se paga por cada euro anunciado: con NIF-IVA, sin el IVA de origen.
  const paid = (r: Regime) => (r === "general" && buyer === "professional" ? 1 / (1 + originVat!) : 1);

  function netFor(r: Regime, price: number): number {
    const spent = price * paid(r) * (1 + tax + transfer) + fixed!;
    const gross = sale! - spent;
    if (particular) return gross - incomeTax(gross + preparation, scale);
    return gross - (r === "margin" ? Math.max(sale! - price, 0) : sale!) * vat;
  }

  /** Precio anunciado más alto que deja la ganancia pedida. */
  function maxFor(r: Regime): number | null {
    if (sale == null || profit == null || fixed == null) return null;
    const unit = paid(r) * (1 + tax + transfer);
    if (particular) {
      // Ganancia antes de IRPF que hace falta para quedarse con `profit`.
      const gain = beforeTax(profit + preparation, scale) - preparation;
      return Math.floor((sale - fixed - gain) / unit);
    }
    if (r === "general") return Math.floor((sale * (1 - vat) - fixed - profit) / unit);
    const max = (sale * (1 - vat) - fixed - profit) / (1 + tax - vat);
    return Math.floor(max > sale ? (sale - fixed - profit) / (1 + tax) : max);
  }

  // Sin saber cómo factura, se supone lo que menos deja pagar.
  const worst: Regime = originVat != null && maxFor("general")! < maxFor("margin")! ? "general" : "margin";
  const regime = originVat == null ? "margin" : (regimeChoice ?? worst);
  const max = maxFor(regime);

  const edited = saleText != null || profitText != null || Object.keys(stored).length > 0;
  const choice = <T extends string>(label: string, value: T, options: Record<T, string>, onChange: (value: T) => void) => (
    <Field label={label}>
      <select className={controlClass} value={value} onChange={(event) => onChange(event.target.value as T)}>
        {Object.entries<string>(options).map(([option, text]) => <option key={option} value={option}>{text}</option>)}
      </select>
    </Field>
  );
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

      <div className="grid gap-4 sm:grid-cols-2">
        {choice("Compro como", buyer, BUYERS, setBuyer)}
        {choice("Me lo vende", seller, SELLERS, setSeller)}
        {originVat != null && choice("Cómo factura", regime, REGIMES, setRegime)}
        {choice(
          "Mi comunidad autónoma",
          chosenRegion?.code ?? "",
          Object.fromEntries(terms.regions.map((r) => [r.code, r.name])),
          (code) => {
            saveRegion(code);
            // El margen de la ficha se calcula en el servidor.
            router.refresh();
          },
        )}
      </div>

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
                . A ese precio {netFor(regime, askingPrice) >= 0 ? "ganarías" : "perderías"} {fmtMoney(Math.abs(netFor(regime, askingPrice)))}.
              </p>
            )}
          </>
        )}
      </div>

      {originVat != null && max != null && (
        <p className="text-sm">
          Pregunta al vendedor cómo factura.{" "}
          {(Object.keys(REGIMES) as Regime[]).map((r) => `${REGIMES[r]}: hasta ${fmtMoney(Math.max(maxFor(r)!, 0))}`).join(". ")}.
        </p>
      )}

      <details className="text-sm">
        <summary className={linkClass}>Cambiar transporte y gastos{fixed != null && ` (${fmtMoney(fixed)})`}</summary>
        <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {names.map((name) => input(`${COST_LABELS[name]} (€)`, costText(name), (value) => save({ ...stored, [keyOf(name)]: value })))}
        </div>
      </details>
      <p className="text-sm text-muted">
        {particular
          ? `Como particular no repercutes IVA: se descuenta el IRPF de la ganancia (del ${percent(scale[0][1])} al ${percent(scale[scale.length - 1][1])} según cuánto ganes en el año)${byPrivate ? ` y el ${percent(transfer)} de ITP por comprar a un particular${chosenRegion?.official ? "" : " (tipo estatal, sin confirmar para tu comunidad)"}. No se cuentan las cuotas fijas de coches viejos ni los tipos especiales por potencia` : ""}. Si revendes de forma habitual es una actividad económica y tienes que darte de alta.`
          : `Descuenta el IVA ${regime === "margin" ? "de la diferencia entre venta y compra" : "de toda la venta"}, antes del impuesto sobre tus beneficios.`}
        {tax > 0 && ` Incluye el impuesto de matriculación (${percent(tax)} de la compra).`}
        {terms.seller_fees > 0 && ` Incluye ${fmtMoney(terms.seller_fees)} de gastos que cobra el vendedor aparte.`} Los gastos de partida son orientativos.
      </p>
      {edited && (
        <button type="button" className={`text-sm ${linkClass}`} onClick={() => { setSale(null); setProfit(null); setBuyer(null); setSeller(null); setRegime(null); save({}); }}>
          Volver a los valores de partida
        </button>
      )}
    </div>
  );
}
