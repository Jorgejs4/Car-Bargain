"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { fetchBrands, fetchModels, fetchVariants, saveSearch } from "@/lib/api";
import { brandLabel, FUEL_OPTIONS, SELLER_OPTIONS, TRANSMISSION_OPTIONS } from "@/lib/format";
import { buttonPrimary, buttonSecondary, controlClass, Field, linkClass, Notice } from "@/components/ui";
import { loginHref, useSession } from "@/lib/session";

const REGION_OPTIONS = [
  { value: "ES", label: "España" },
  { value: "EU", label: "Resto de Europa" },
];

const TEXT_FILTERS = [
  "brand", "model", "variant", "region", "price_min", "price_max", "year_min", "year_max",
  "mileage_min", "mileage_max", "fuel", "transmission", "seller_type", "min_absolute_margin",
] as const;

type FilterKey = (typeof TEXT_FILTERS)[number];

export type FilterMode = "home" | "import" | "history";

function FilterFormInner({ mode }: { mode: FilterMode }) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const [values, setValues] = useState<Record<FilterKey, string>>(
    () => Object.fromEntries(TEXT_FILTERS.map((key) => [key, searchParams.get(key) ?? ""])) as Record<FilterKey, string>,
  );
  const [onlyDeals, setOnlyDeals] = useState(searchParams.get("gangas") !== "no");
  const [open, setOpen] = useState(false);
  const [brands, setBrands] = useState<string[]>([]);
  const [models, setModels] = useState<string[]>([]);
  const [variants, setVariants] = useState<string[]>([]);
  const { brand, model } = values;

  useEffect(() => {
    fetchBrands().then(setBrands).catch(() => {});
  }, []);

  useEffect(() => {
    if (brand) void fetchModels(brand).then(setModels).catch(() => setModels([]));
  }, [brand]);

  useEffect(() => {
    if (brand && model) void fetchVariants(brand, model).then(setVariants).catch(() => setVariants([]));
  }, [brand, model]);

  function set(key: FilterKey, value: string) {
    setValues((current) => ({
      ...current,
      [key]: value,
      ...(key === "brand" ? { model: "", variant: "" } : key === "model" ? { variant: "" } : {}),
    }));
  }

  function currentParams(): Record<string, string> {
    const params: Record<string, string> = {};
    for (const key of TEXT_FILTERS) if (values[key]) params[key] = values[key];
    const sort = searchParams.get("sort");
    if (sort) params.sort = sort;
    if (mode === "home" && !onlyDeals) params.gangas = "no";
    return params;
  }

  function apply(event: FormEvent) {
    event.preventDefault();
    router.push(`${pathname}?${new URLSearchParams(currentParams())}`);
    setOpen(false);
  }

  const activeCount =
    TEXT_FILTERS.filter((key) => searchParams.get(key)).length + (searchParams.get("gangas") === "no" ? 1 : 0);

  const select = (key: FilterKey, label: string, options: { value: string; label: string }[], all: string, disabled = false) => (
    <Field label={label}>
      <select className={controlClass} value={values[key]} disabled={disabled} onChange={(e) => set(key, e.target.value)}>
        <option value="">{all}</option>
        {/* La opción elegida debe existir aunque la lista aún no haya llegado. */}
        {values[key] && !options.some((option) => option.value === values[key]) && <option value={values[key]}>{values[key]}</option>}
        {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
    </Field>
  );
  const plain = (items: string[]) => items.map((item) => ({ value: item, label: item }));
  const number = (key: FilterKey, label: string, placeholder: string) => (
    <input
      aria-label={label}
      className={controlClass}
      type="number"
      inputMode="numeric"
      min={0}
      value={values[key]}
      placeholder={placeholder}
      onChange={(e) => set(key, e.target.value)}
    />
  );

  return (
    <div className="rounded-lg bg-surface">
      <button
        type="button"
        aria-expanded={open}
        aria-controls="filtros"
        onClick={() => setOpen(!open)}
        className="flex min-h-12 w-full items-center justify-between px-4 font-semibold lg:hidden"
      >
        {activeCount ? `Filtros (${activeCount})` : "Filtros"}
        <span className="text-sm text-link">{open ? "Ocultar" : "Mostrar"}</span>
      </button>

      <form id="filtros" onSubmit={apply} className={`${open ? "block" : "hidden"} space-y-5 p-4 lg:block lg:p-5`}>
        {mode === "home" && (
          <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" className="mt-0.5 size-5 shrink-0 accent-primary" checked={onlyDeals} onChange={(e) => setOnlyDeals(e.target.checked)} />
            <span>
              <span className="font-semibold">Solo oportunidades</span>
              <span className="block text-muted">Por debajo de su valor y sin problemas declarados.</span>
            </span>
          </label>
        )}

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1">
          {select("brand", "Marca", brands.map((item) => ({ value: item, label: brandLabel(item) })), "Todas")}
          {select("model", "Modelo", plain(brand ? models : []), "Todos", !brand)}
          {select("variant", "Versión", plain(model ? variants : []), "Todas", !model)}
          {mode !== "import" && select("region", "País de origen", REGION_OPTIONS, "Toda Europa")}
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
          <Field label="Margen mínimo (€)">{number("min_absolute_margin", "Margen mínimo", "Por ejemplo, 500")}</Field>
        </div>

        <div className="flex flex-wrap gap-2">
          <button type="submit" className={`${buttonPrimary} flex-1`}>Aplicar filtros</button>
          <button type="button" onClick={() => { router.push(pathname); setOpen(false); }} disabled={!activeCount} className={buttonSecondary}>
            Quitar filtros
          </button>
        </div>
      </form>

      {mode === "home" && (
        <div className={`${open ? "block" : "hidden"} border-t border-line p-4 lg:block lg:p-5`}>
          <SaveSearch filters={currentParams} />
        </div>
      )}
    </div>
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

function SaveSearch({ filters }: { filters: () => Record<string, string> }) {
  const router = useRouter();
  const session = useSession();
  const [name, setName] = useState("");
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setState("saving");
    try {
      await saveSearch(name.trim(), filters());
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
      {state === "saved" && <Notice tone="good">Búsqueda guardada.</Notice>}
      {state === "error" && <Notice tone="bad">No se pudo guardar la búsqueda. Inténtalo de nuevo.</Notice>}
    </form>
  );
}

function KeyedFilterForm({ mode }: { mode: FilterMode }) {
  // Al abrir otra búsqueda o ir atrás, el formulario refleja la dirección actual.
  return <FilterFormInner key={useSearchParams().toString()} mode={mode} />;
}

export function FilterForm({ mode }: { mode: FilterMode }) {
  return (
    <Suspense fallback={<div className="h-12 rounded-lg bg-surface lg:h-[40rem]" />}>
      <KeyedFilterForm mode={mode} />
    </Suspense>
  );
}
