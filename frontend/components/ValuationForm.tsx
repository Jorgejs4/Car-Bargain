"use client";

import { useEffect, useState, type FormEvent } from "react";
import { fetchBrands, fetchModels, valueCar, type ValuationRequest, type ValuationResult } from "@/lib/api";
import { brandLabel, countryName, fmtMoney, FUEL_OPTIONS, TRANSMISSION_OPTIONS } from "@/lib/format";
import { buttonPrimary, controlClass, DataList, DataRow, Field, Notice, Panel } from "@/components/ui";
import { OfferCalculator } from "@/components/OfferCalculator";

const COUNTRIES = ["ES", "DE", "FR", "IT", "NL", "BE", "AT", "LU"];
const KW_PER_CV = 0.7355;

export function ValuationForm() {
  const [brands, setBrands] = useState<string[]>([]);
  const [models, setModels] = useState<string[]>([]);
  const [brand, setBrand] = useState("");
  const [result, setResult] = useState<{ id: number; car: ValuationRequest; data: ValuationResult } | null>(null);
  const [error, setError] = useState(false);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    fetchBrands().then(setBrands).catch(() => setError(true));
  }, []);

  useEffect(() => {
    if (brand) void fetchModels(brand).then(setModels).catch(() => setError(true));
  }, [brand]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const optional = (name: string) => (text(name) ? Number(text(name)) : undefined);
    const car: ValuationRequest = {
      brand,
      model: text("model"),
      year: Number(text("year")),
      mileage: Number(text("mileage")),
      fuel: text("fuel"),
      country: text("country"),
      price: optional("price"),
      version: text("version") || undefined,
      transmission: text("transmission"),
      power_kw: Math.round(Number(text("power_cv")) * KW_PER_CV),
      co2_g_km: optional("co2"),
    };
    setPending(true);
    setError(false);
    try {
      const data = await valueCar(car);
      setResult({ id: Date.now(), car, data });
    } catch {
      setResult(null);
      setError(true);
    } finally {
      setPending(false);
    }
  }

  const number = (name: string, label: string, props: { required?: boolean; min?: number; max?: number; placeholder?: string } = {}) => (
    <Field label={label}>
      <input name={name} type="number" inputMode="numeric" className={controlClass} min={0} {...props} />
    </Field>
  );

  return (
    <>
      <Panel>
        <form onSubmit={submit} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Marca">
              <select className={controlClass} required value={brand} onChange={(e) => { setBrand(e.target.value); setModels([]); }}>
                <option value="">Elige una marca</option>
                {brands.map((item) => <option key={item} value={item}>{brandLabel(item)}</option>)}
              </select>
            </Field>
            <Field label="Modelo">
              <select name="model" className={controlClass} required disabled={!brand}>
                <option value="">Elige un modelo</option>
                {models.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </Field>
            {number("year", "Año de matriculación", { required: true, min: 1950, max: new Date().getFullYear() })}
            {number("mileage", "Kilómetros", { required: true })}
            <Field label="Combustible">
              <select name="fuel" className={controlClass} required defaultValue="">
                <option value="">Elige uno</option>
                {FUEL_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select>
            </Field>
            <Field label="País donde está">
              <select name="country" className={controlClass} defaultValue="DE">
                {COUNTRIES.map((code) => <option key={code} value={code}>{countryName(code)}</option>)}
              </select>
            </Field>
            {number("price", "Precio que piden (€, opcional)", { min: 1 })}
            {number("power_cv", "Potencia (CV)", { required: true, min: 1, max: 2000 })}
            {number("co2", "CO₂ (g/km, opcional)", { max: 1000, placeholder: "Para el impuesto" })}
            <Field label="Cambio">
              <select name="transmission" className={controlClass} required defaultValue="">
                <option value="">Elige uno</option>
                {TRANSMISSION_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select>
            </Field>
          </div>
          <Field label="Versión y acabado, como lo escribe el anuncio (opcional)">
            <input name="version" className={controlClass} maxLength={200} placeholder="Por ejemplo, S line 35 TDI" />
          </Field>
          <p className="text-sm text-muted">Con la versión es más fácil calcular el precio máximo de compra.</p>
          <button type="submit" className={buttonPrimary} disabled={pending}>{pending ? "Calculando…" : "Valorar"}</button>
        </form>
      </Panel>
      {error && <Notice tone="bad">No se ha podido conectar con el servidor. Vuelve a intentarlo en un momento.</Notice>}
      {result && <Result key={result.id} {...result} />}
    </>
  );
}

function Result({ car, data: { analysis, offer } }: { car: ValuationRequest; data: ValuationResult }) {
  const markets = analysis.cheapest.map((country) => [country, analysis.markets[country]] as const);
  return (
    <div aria-live="polite" className="space-y-6">
      <Panel title="Precio máximo de compra">
        <OfferCalculator terms={offer} askingPrice={car.price ?? null} />
        {car.country !== "ES" && car.co2_g_km == null && car.fuel !== "electric" && (
          <div className="mt-4"><Notice tone="warn">Sin el CO₂, el impuesto se calcula con el tipo máximo. Ponlo si lo sabes.</Notice></div>
        )}
        {analysis.warnings.includes("suspicious_price") && (
          <div className="mt-4"><Notice tone="warn">El precio se aleja demasiado del de mercado: revisa bien el coche y sus papeles antes de pagar nada.</Notice></div>
        )}
        {analysis.warnings.includes("new_vehicle_vat") && car.country !== "ES" && (
          <div className="mt-4"><Notice tone="warn">Con 6.000 km o menos puede contar como vehículo nuevo y pagar el IVA en España. No está incluido.</Notice></div>
        )}
      </Panel>
      <Panel title="Valor por país">
        {markets.length > 0 ? (
          <>
            <DataList>
              {markets.map(([country, market]) => (
                <DataRow
                  key={country}
                  label={`${countryName(country)}${market.comparables > 0 ? `, ${market.comparables} comparables` : ""}${market.confidence === "medium" ? ", orientativo" : ""}`}
                >
                  {fmtMoney(market.value)}
                </DataRow>
              ))}
            </DataList>
            <p className="mt-3 text-sm text-muted">Precios de anuncio, no de venta cerrada. La venta del cálculo es más prudente.</p>
          </>
        ) : (
          <p className="text-sm text-muted">No hay coches comparables suficientes, así que no se estima un valor.</p>
        )}
      </Panel>
    </div>
  );
}
