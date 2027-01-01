"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useOptimistic, useRef, useState, useTransition, type FormEvent, type ReactNode } from "react";
import { fetchBrands, fetchModelCounts, fetchModels, fetchVariants, saveSearch, type ModelCount } from "@/lib/api";
import { parseFilters, parseHomeFilters } from "@/lib/filters";
import { brandLabel, FUEL_OPTIONS, SELLER_OPTIONS, TRANSMISSION_OPTIONS } from "@/lib/format";
import { RegionSelect } from "@/components/RegionSelect";
import { useRegion } from "@/lib/region";
import { BUYER_OPTIONS, parseBuyer } from "@/lib/buyers";
import { buttonSecondary, controlClass, Field, linkClass, Notice } from "@/components/ui";
import { loginHref, useSession } from "@/lib/session";

const REGION_OPTIONS = [
  { value: "ES", label: "España" },
  { value: "EU", label: "Resto de Europa" },
];

const TEXT_FILTERS = [
  "brand", "model", "variant", "region", "price_min", "price_max", "year_min", "year_max",
  "mileage_min", "mileage_max", "fuel", "transmission", "seller_type", "min_margin", "min_days_on_sale",
] as const;

type FilterKey = (typeof TEXT_FILTERS)[number];

export type FilterMode = "home" | "history";

function FilterFormInner({ mode }: { mode: FilterMode }) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  // La dirección manda. Mientras llegan los resultados se enseña ya lo elegido.
  const [pending, startTransition] = useTransition();
  const [query, setQuery] = useOptimistic(searchParams.toString());
  const params = new URLSearchParams(query);
  const values = Object.fromEntries(TEXT_FILTERS.map((key) => [key, params.get(key) ?? ""])) as Record<FilterKey, string>;
  const onlyDeals = params.get("gangas") !== "no";
  const onlyDropped = params.get("price_dropped") === "true";
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);

  // Al plegarse el panel la página encoge: sin esto se queda a media lista.
  function showResults() {
    setOpen(false);
    requestAnimationFrame(() => toggle.current?.scrollIntoView({ block: "start" }));
  }
  const [brands, setBrands] = useState<string[]>([]);
  const [models, setModels] = useState<string[]>([]);
  const [variants, setVariants] = useState<string[]>([]);
  const [counts, setCounts] = useState<{ key: string; rows: ModelCount[] } | null>(null);
  const { brand, model } = values;

  // Cambiar de marca, modelo, orden o página no cambia las cuentas: no se vuelven a pedir.
  const countParams = new URLSearchParams(query);
  for (const key of ["brand", "model", "variant", "sort", "page"]) countParams.delete(key);
  const countKey = countParams.toString();
  const region = useRegion();

  useEffect(() => {
    const asked = Object.fromEntries(new URLSearchParams(countKey));
    const filters = mode === "home" ? parseHomeFilters(asked) : parseFilters(asked, "net_margin-desc");
    let current = true;
    // Sin cuentas, los desplegables siguen sirviendo.
    fetchModelCounts({ ...filters, buyer_region: region }, mode === "history")
      .then((rows) => { if (current) setCounts({ key: countKey, rows }); })
      .catch(() => {});
    return () => { current = false; };
  }, [countKey, mode, region]);

  useEffect(() => {
    fetchBrands().then(setBrands).catch(() => {});
  }, []);

  useEffect(() => {
    if (brand) void fetchModels(brand).then(setModels).catch(() => setModels([]));
  }, [brand]);

  useEffect(() => {
    if (brand && model) void fetchVariants(brand, model).then(setVariants).catch(() => setVariants([]));
  }, [brand, model]);

  function apply(changes: Record<string, string>) {
    const next = new URLSearchParams(query);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (next.toString() === query) return;
    next.delete("page");
    startTransition(() => {
      setQuery(next.toString());
      router.push(`${pathname}?${next}`, { scroll: false });
    });
  }

  function set(key: FilterKey, value: string) {
    apply({
      [key]: value,
      ...(key === "brand" ? { model: "", variant: "" } : key === "model" ? { variant: "" } : {}),
    });
  }

  // En la portada el país se elige con las pestañas: no es un filtro que quitar.
  const filterKeys = TEXT_FILTERS.filter((key) => mode !== "home" || key !== "region");
  const activeCount =
    filterKeys.filter((key) => values[key]).length + (mode === "home" && !onlyDeals ? 1 : 0) + (onlyDropped ? 1 : 0);

  const select = (key: FilterKey, label: string, options: { value: string; label: string; disabled?: boolean }[], all: string, disabled = false) => (
    <Field label={label}>
      <select className={controlClass} value={values[key]} disabled={disabled} onChange={(e) => set(key, e.target.value)}>
        <option value="">{all}</option>
        {/* La opción elegida debe existir aunque la lista aún no haya llegado. */}
        {values[key] && !options.some((option) => option.value === values[key]) && <option value={values[key]}>{values[key]}</option>}
        {options.map((option) => <option key={option.value} value={option.value} disabled={option.disabled}>{option.label}</option>)}
      </select>
    </Field>
  );
  const plain = (items: string[]) => items.map((item) => ({ value: item, label: item }));
  const rows = counts?.key === countKey ? counts.rows : null;
  // El filtro de modelo busca por trozo de nombre («Polo» incluye «Polo GTI»): se cuenta igual.
  const counted = (value: string, label: string, matches: (row: ModelCount) => boolean, chosen: string) => {
    if (!rows) return { value, label };
    const total = rows.filter(matches).reduce((sum, row) => sum + row.count, 0);
    return { value, label: `${label} (${total.toLocaleString("es-ES")})`, disabled: !total && value !== chosen };
  };
  const number = (key: FilterKey, label: string, placeholder: string) => (
    <NumberInput label={label} placeholder={placeholder} value={values[key]} onApply={(value) => set(key, value)} />
  );

  return (
    <div className="rounded-lg bg-surface">
      <button
        ref={toggle}
        type="button"
        aria-expanded={open}
        aria-controls="filtros"
        onClick={() => setOpen(!open)}
        className="flex min-h-12 w-full items-center justify-between px-4 font-semibold lg:hidden"
      >
        {activeCount ? `Filtros (${activeCount})` : "Filtros"}
        <span className="text-sm text-link">{open ? "Ocultar" : "Mostrar"}</span>
      </button>

      <div id="filtros" className={`${open ? "block" : "hidden"} space-y-5 p-4 lg:block lg:p-5`}>
        {mode === "home" && (
          <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" className="mt-0.5 size-5 shrink-0 accent-primary" checked={onlyDeals} onChange={(e) => apply({ gangas: e.target.checked ? "" : "no" })} />
            <span>
              <span className="font-semibold">Solo oportunidades</span>
              <span className="block text-muted">Dejan al menos 500 € netos al venderlos en España y no declaran problemas.</span>
            </span>
          </label>
        )}

        <RegionSelect />

        <Field label="Compro como">
          <select className={controlClass} value={parseBuyer(params.get("comprador")) ?? ""} onChange={(e) => apply({ comprador: e.target.value })}>
            <option value="">Por defecto</option>
            {BUYER_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </Field>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1">
          {select("brand", "Marca", brands.map((item) => counted(item, brandLabel(item), (row) => row.brand === item.toLowerCase(), brand)), "Todas")}
          {select("model", "Modelo", (brand ? models : []).map((item) => counted(item, item, (row) => row.brand === brand.toLowerCase() && !!row.model?.includes(item.toLowerCase()), model)), "Todos", !brand)}
          {select("variant", "Versión", plain(model ? variants : []), "Todas", !model)}
          {mode !== "home" && select("region", "País de origen", REGION_OPTIONS, "Toda Europa")}
          <Range legend="Precio (€)">
            {number("price_min", "Precio mínimo", "Desde")}
            {number("price_max", "Precio máximo", "Hasta")}
          </Range>
          <Range legend="Año">
            {number("year_min", "Año mínimo", "Desde")}
            {number("year_max", "Año máximo", "Hasta")}
          </Range>
          <Range legend="Kilómetros">
            {number("mileage_min", "Kilómetros mínimos", "Desde")}
            {number("mileage_max", "Kilómetros máximos", "Hasta")}
          </Range>
          {select("fuel", "Combustible", FUEL_OPTIONS, "Todos")}
          {select("transmission", "Cambio", TRANSMISSION_OPTIONS, "Todos")}
          {select("seller_type", "Vendedor", SELLER_OPTIONS, "Todos")}
          <Field label="Margen neto mínimo (€)">{number("min_margin", "Margen neto mínimo", "Por ejemplo, 1500")}</Field>
          <Field label="Días mínimos a la venta">{number("min_days_on_sale", "Días mínimos a la venta", "Por ejemplo, 60")}</Field>
        </div>

        <label className="flex items-start gap-3 text-sm">
          <input type="checkbox" className="mt-0.5 size-5 shrink-0 accent-primary" checked={onlyDropped} onChange={(e) => apply({ price_dropped: e.target.checked ? "true" : "" })} />
          <span className="font-semibold">Solo los que han bajado de precio</span>
        </label>

        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={showResults} className={`${buttonSecondary} flex-1 lg:hidden`}>Ver resultados</button>
          <button
            type="button"
            onClick={() => apply(Object.fromEntries([...filterKeys, "gangas", "price_dropped"].map((key) => [key, ""])))}
            disabled={!activeCount}
            className={`${buttonSecondary} flex-1`}
          >
            Quitar filtros
          </button>
        </div>
        <p role="status" className="min-h-5 text-sm text-muted">{pending && "Actualizando resultados…"}</p>
      </div>

      {mode === "home" && (
        <div className={`${open ? "block" : "hidden"} border-t border-line p-4 lg:block lg:p-5`}>
          {/* La pestaña se guarda siempre, para avisar solo de lo que se está mirando. */}
          <SaveSearch filters={{ ...Object.fromEntries([...params].filter(([key]) => key !== "page")), region: params.get("region")?.toUpperCase() === "ES" ? "ES" : "EU" }} />
        </div>
      )}
    </div>
  );
}

const TYPING_DELAY_MS = 600;

/** Número que se aplica solo al dejar de escribir, con Intro o al salir del campo. */
function NumberInput({ label, value, placeholder, onApply }: { label: string; value: string; placeholder: string; onApply: (value: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  function applyNow() {
    clearTimeout(timer.current);
    if (draft !== null) onApply(draft);
  }

  return (
    <input
      aria-label={label}
      className={controlClass}
      type="number"
      inputMode="numeric"
      min={0}
      value={draft ?? value}
      placeholder={placeholder}
      onChange={(e) => {
        const next = e.target.value;
        setDraft(next);
        clearTimeout(timer.current);
        timer.current = setTimeout(() => onApply(next), TYPING_DELAY_MS);
      }}
      onKeyDown={(e) => { if (e.key === "Enter") applyNow(); }}
      onBlur={() => { applyNow(); setDraft(null); }}
    />
  );
}

function Range({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1.5 text-sm font-medium">{legend}</legend>
      <div className="grid grid-cols-2 gap-2">{children}</div>
    </fieldset>
  );
}

function SaveSearch({ filters }: { filters: Record<string, string> }) {
  const router = useRouter();
  const session = useSession();
  const [name, setName] = useState("");
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setState("saving");
    try {
      await saveSearch(name.trim(), filters);
      setName("");
      setState("saved");
    } catch {
      setState("error");
    }
  }

  if (!session) {
    return (
      <p className="text-sm text-muted">
        <button type="button" onClick={() => router.push(loginHref())} className={linkClass}>Inicia sesión</button> para guardar esta búsqueda.
      </p>
    );
  }
  return (
    <form onSubmit={submit} className="space-y-3">
      <Field label="Guardar esta búsqueda">
        <input required pattern=".*\S.*" maxLength={100} className={controlClass} value={name} placeholder="Nombre, por ejemplo: Golf diésel" onChange={(e) => { setName(e.target.value); setState("idle"); }} />
      </Field>
      <button type="submit" disabled={state === "saving"} className={`${buttonSecondary} w-full`}>
        {state === "saving" ? "Guardando…" : "Guardar búsqueda"}
      </button>
      {state === "saved" && <Notice tone="good">Búsqueda guardada. Te avisaremos de los coches nuevos y de los que cambien de precio.</Notice>}
      {state === "error" && <Notice tone="bad">No se pudo guardar la búsqueda. Inténtalo de nuevo.</Notice>}
    </form>
  );
}

export function FilterForm({ mode }: { mode: FilterMode }) {
  return (
    <Suspense fallback={<div className="h-12 rounded-lg bg-surface lg:h-[40rem]" />}>
      <FilterFormInner mode={mode} />
    </Suspense>
  );
}
