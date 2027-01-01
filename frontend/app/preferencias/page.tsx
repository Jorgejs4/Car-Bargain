"use client";

import { useEffect, useState } from "react";
import { evaluateAlerts, fetchPreferences, savePreferences, type AlertPreferences } from "@/lib/api";
import { buttonPrimary, buttonSecondary, controlClass, Field, Notice, Page, PageHeader, Panel } from "@/components/ui";
import { RequireSession } from "@/components/RequireSession";
import { PushPanel } from "@/components/PushPanel";
import { FUEL_OPTIONS, TRANSMISSION_OPTIONS } from "@/lib/format";

type NumberKey =
  | "max_purchase_price" | "max_total_cost" | "min_profit" | "min_roi"
  | "max_risk_score" | "max_mileage" | "year_min";

function numOrNull(v: string): number | null {
  if (v === "" || v === undefined) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

const EMPTY: AlertPreferences = {
  max_purchase_price: null,
  max_total_cost: null,
  min_profit: null,
  min_roi: null,
  min_bargain_score: null,
  max_risk_score: null,
  brands: [],
  fuel: null,
  transmission: null,
  max_mileage: null,
  year_min: null,
  region: null,
  notify_web: true,
  notify_email: false,
};

export default function PreferenciasPage() {
  return (
    <RequireSession title="Configurar avisos" reason="Los avisos dependen de tus criterios y solo los recibes tú.">
      <Preferences />
    </RequireSession>
  );
}

function Preferences() {
  const [prefs, setPrefs] = useState<AlertPreferences>(EMPTY);
  const [brandsInput, setBrandsInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [evaluating, setEvaluating] = useState(false);
  const [lastResult, setLastResult] = useState<{checked: number; matched: number; notified: number; deduped: number} | null>(null);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchPreferences()
      .then((p) => {
        setPrefs({ ...EMPTY, ...p, brands: p.brands ?? [] });
        setBrandsInput((p.brands ?? []).join(", "));
      })
      .catch(() => setError("No se pudieron cargar tus preferencias. Recarga la página antes de guardar."));
  }, []);

  function update<K extends keyof AlertPreferences>(key: K, value: AlertPreferences[K]) {
    setPrefs((p) => ({ ...p, [key]: value }));
  }

  async function onSave() {
    setSaving(true);
    setError(null);
    setSavedAt(null);
    try {
      const payload: AlertPreferences = {
        ...prefs,
        brands: brandsInput
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      };
      const saved = await savePreferences(payload);
      setPrefs({ ...EMPTY, ...saved, brands: saved.brands ?? [] });
      setSavedAt(new Date().toLocaleTimeString("es-ES"));
    } catch {
      setError("No se pudieron guardar las preferencias. Inténtalo de nuevo.");
    } finally {
      setSaving(false);
    }
  }

  async function onEvaluate() {
    setEvaluating(true);
    setError(null);
    setLastResult(null);
    try {
      const r = await evaluateAlerts();
      setLastResult(r);
    } catch {
      setError("No se pudo completar la búsqueda. Inténtalo de nuevo.");
    } finally {
      setEvaluating(false);
    }
  }

  const number = (key: NumberKey, label: string, placeholder: string, percent = false) => {
    const value = prefs[key];
    return (
      <Field label={label}>
        <input
          type="number"
          min={0}
          max={percent ? 100 : undefined}
          className={controlClass}
          value={value == null ? "" : percent ? Math.round(value * 100) : value}
          placeholder={`Por ejemplo, ${placeholder}`}
          onChange={(e) => {
            const parsed = numOrNull(e.target.value);
            update(key, percent && parsed != null ? parsed / 100 : parsed);
          }}
        />
      </Field>
    );
  };
  const select = (key: "fuel" | "transmission" | "region", label: string, all: string, options: { value: string; label: string }[]) => (
    <Field label={label}>
      <select className={controlClass} value={prefs[key] ?? ""} onChange={(e) => update(key, e.target.value || null)}>
        <option value="">{all}</option>
        {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
    </Field>
  );
  const channel = (key: "notify_web" | "notify_email", label: string) => (
    <label className="flex min-h-10 items-center gap-3">
      <input type="checkbox" className="size-5 accent-primary" checked={prefs[key]} onChange={(e) => update(key, e.target.checked)} />
      {label}
    </label>
  );

  return (
    <Page width="narrow">
      <PageHeader title="Configurar avisos">
        Recibirás un aviso cuando un coche cumpla todos estos criterios. Deja vacío lo que no te importe; si no rellenas nada, solo te avisaremos de las oportunidades. También te avisaremos si baja un favorito y si sale un coche o cambia un precio en tus búsquedas guardadas, salvo en las que quites «Avisarme».
      </PageHeader>

      <PushPanel />

      <Panel title="Presupuesto">
        <div className="grid gap-4 sm:grid-cols-2">
          {number("max_purchase_price", "Precio máximo del coche (€)", "15000")}
          {number("max_total_cost", "Coste total máximo en España (€)", "20000")}
        </div>
      </Panel>

      <Panel title="Rentabilidad">
        <p className="mb-4 text-sm text-muted">Margen neto: venta estimada en España menos la compra, la importación, el IVA y los gastos de reventa.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          {number("min_profit", "Margen neto mínimo (€)", "500")}
          {number("min_roi", "Rentabilidad mínima (%)", "10", true)}
          {number("max_risk_score", "Riesgo máximo (%)", "70", true)}
        </div>
      </Panel>

      <Panel title="Coche">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Marcas, separadas por comas">
            <input className={controlClass} value={brandsInput} onChange={(e) => setBrandsInput(e.target.value)} placeholder="Por ejemplo, BMW, Audi" />
          </Field>
          {select("region", "País de origen", "Toda Europa", [{ value: "ES", label: "España" }, { value: "EU", label: "Resto de Europa" }])}
          {select("fuel", "Combustible", "Todos", FUEL_OPTIONS)}
          {select("transmission", "Cambio", "Todos", TRANSMISSION_OPTIONS)}
          {number("max_mileage", "Kilómetros máximos", "200000")}
          {number("year_min", "Año mínimo", "2015")}
        </div>
      </Panel>

      <Panel title="Dónde avisarte">
        <div className="flex flex-wrap gap-x-8">
          {channel("notify_web", "En la web, en la campana")}
          {channel("notify_email", "Por email")}
        </div>
        <p className="mt-2 text-sm text-muted">El email solo llega si el servidor de correo está configurado.</p>
      </Panel>

      {error && <Notice tone="bad">{error}</Notice>}
      {savedAt && <Notice tone="good">Preferencias guardadas a las {savedAt}.</Notice>}
      {lastResult && (
        <Notice tone="good">
          {lastResult.checked} coches revisados: {lastResult.matched} cumplen tus criterios y {lastResult.notified} son avisos nuevos.
        </Notice>
      )}
      <div className="flex flex-wrap gap-3">
        <button type="button" onClick={onSave} disabled={saving} className={buttonPrimary}>{saving ? "Guardando…" : "Guardar preferencias"}</button>
        <button type="button" onClick={onEvaluate} disabled={evaluating} className={buttonSecondary}>{evaluating ? "Buscando…" : "Buscar coincidencias ahora"}</button>
      </div>
    </Page>
  );
}
