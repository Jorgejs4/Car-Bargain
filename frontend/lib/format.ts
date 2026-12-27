import type { ListingListItem, ListingStatus } from "@/lib/api";

export function fmtMoney(value: number | null | undefined, currency: string | null = "EUR"): string {
  if (value == null) return "Sin dato";
  const symbol = currency == null || currency === "EUR" ? "€" : currency;
  // `always`: sin ello, en español 9536 se escribe sin punto y 10536 con él.
  return `${value.toLocaleString("es-ES", { maximumFractionDigits: 0, useGrouping: "always" })}\u00a0${symbol}`;
}

export function fmtKm(value: number | null | undefined): string {
  return value == null ? "Km sin indicar" : `${value.toLocaleString("es-ES", { useGrouping: "always" })}\u00a0km`;
}

export function fmtPercent(ratio: number): string {
  return `${Math.round(ratio * 100)}\u00a0%`;
}

export function fmtDateTime(iso: string): string {
  return new Date(iso).toLocaleString("es-ES", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Europe/Madrid",
  });
}

export function fmtDate(iso: string): string {
  return new Date(iso).toLocaleDateString("es-ES", {
    day: "numeric",
    month: "short",
    timeZone: "Europe/Madrid",
  });
}

/** «Publicado hace 12 días», o «Visto» si el portal no da la fecha de publicación. */
export function onSaleLabel(listing: Pick<ListingListItem, "status" | "days_on_sale" | "published_at">): string {
  const { status, days_on_sale: days, published_at } = listing;
  const time = days === 1 ? "1 día" : `${days.toLocaleString("es-ES", { useGrouping: "always" })} días`;
  // Sin ver no quiere decir vendido ni retirado: solo se sabe hasta cuándo se vio.
  if (status === "STALE") return `A la venta al menos ${time}`;
  if (status !== "ACTIVE") return `Estuvo ${time} a la venta`;
  const verb = published_at ? "Publicado" : "Visto por primera vez";
  return days === 0 ? `${verb} hoy` : `${verb} hace ${time}`;
}

const FUEL_LABELS: Record<string, string> = {
  diesel: "Diésel",
  petrol: "Gasolina",
  electric: "Eléctrico",
  hybrid: "Híbrido",
  "plug-in-hybrid": "Híbrido enchufable",
  lpg: "GLP",
  hydrogen: "Hidrógeno",
};

const TRANSMISSION_LABELS: Record<string, string> = {
  automatic: "Automático",
  "semi-automatic": "Semiautomático",
  manual: "Manual",
};

const SELLER_LABELS: Record<string, string> = {
  dealer: "Concesionario",
  private: "Particular",
  commercial: "Profesional",
};

const SOURCE_LABELS: Record<string, string> = {
  autoscout24: "AutoScout24",
  coches_net: "coches.net",
  mobile_de: "mobile.de",
};

export const STATUS_LABELS: Record<ListingStatus, string> = {
  ACTIVE: "Activo",
  STALE: "Sin ver recientemente",
  REMOVED: "Retirado",
  SOLD: "Vendido",
};

const PROBLEM_LABELS: Record<string, string> = {
  has_accident: "accidente",
  has_engine_issue: "avería de motor",
  has_mechanical_issue: "avería mecánica",
  has_gearbox_issue: "avería de caja de cambios",
  has_paper_issue: "problema de papeles",
  has_fire_or_flood_damage: "incendio o inundación",
  not_running: "no arranca o no circula",
  export_or_parts: "para exportación o despiece",
  declared_damaged: "declarado con daños",
};

const labelFrom = (labels: Record<string, string>) => (value: string) => labels[value] ?? value;

export const fuelLabel = labelFrom(FUEL_LABELS);
export const transmissionLabel = labelFrom(TRANSMISSION_LABELS);
export const sellerLabel = labelFrom(SELLER_LABELS);
export const sourceLabel = labelFrom(SOURCE_LABELS);
export const problemLabel = labelFrom(PROBLEM_LABELS);

const toOptions = (labels: Record<string, string>) =>
  Object.entries(labels).map(([value, label]) => ({ value, label }));

export const FUEL_OPTIONS = toOptions(FUEL_LABELS);
export const TRANSMISSION_OPTIONS = toOptions(TRANSMISSION_LABELS);
export const SELLER_OPTIONS = toOptions(SELLER_LABELS);

const countryNames = new Intl.DisplayNames("es", { type: "region" });

export function countryName(code: string): string {
  return countryNames.of(code) ?? code;
}

/** Distintivo internacional que llevan las matrículas de cada país. */
const PLATE_CODES: Record<string, string> = {
  ES: "E", DE: "D", FR: "F", IT: "I", NL: "NL", BE: "B", AT: "A", LU: "L",
};

export function plateCode(country: string): string {
  return PLATE_CODES[country] ?? country;
}

/** Las fuentes escriben la marca de forma distinta: «AUDI» y «Audi» se muestran igual. */
export function brandLabel(brand: string): string {
  if (brand.length <= 3 || brand !== brand.toUpperCase()) return brand;
  return brand.toLowerCase().replace(/(^|[\s-])\p{L}/gu, (letter) => letter.toUpperCase());
}

export function carName(car: { brand?: string | null; model?: string | null } | null): string {
  return [car?.brand && brandLabel(car.brand), car?.model].filter(Boolean).join(" ") || "Vehículo";
}

/** Versión sin repetir la marca y el modelo, que ya van en el título. */
export function versionLabel(car: {
  brand: string | null;
  model: string | null;
  variant: string | null;
  title?: string | null;
}): string | null {
  let text = (car.variant || car.title || "").trim();
  const prefixes = [car.brand, car.model].filter((part): part is string => Boolean(part));
  for (let found = true; found; ) {
    found = false;
    for (const prefix of prefixes) {
      if (text.toLowerCase().startsWith(`${prefix.toLowerCase()} `) || text.toLowerCase() === prefix.toLowerCase()) {
        text = text.slice(prefix.length).trim();
        found = true;
      }
    }
  }
  return text || null;
}
