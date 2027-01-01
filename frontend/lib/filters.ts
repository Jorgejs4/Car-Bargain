import type { ListingFilters } from "@/lib/api";
import { parseBuyer } from "@/lib/buyers";

export type SearchParams = Record<string, string | string[] | undefined>;

function str(value: string | string[] | undefined): string | undefined {
  return typeof value === "string" && value !== "" ? value : undefined;
}

function num(value: string | string[] | undefined): number | undefined {
  const text = str(value);
  if (text === undefined) return undefined;
  const parsed = Number(text);
  return Number.isFinite(parsed) ? parsed : undefined;
}

/** Entero de cero en adelante: la API rechaza los demás en páginas, días, años o kilómetros. */
function whole(value: string | string[] | undefined): number | undefined {
  const parsed = num(value);
  return parsed === undefined ? undefined : Math.max(0, Math.trunc(parsed));
}

/** Filtros comunes de los listados. Cada página añade los suyos. */
export function parseFilters(params: SearchParams, defaultSort: string): ListingFilters {
  const [sort_by, sort_order] = (str(params.sort) ?? defaultSort).split("-", 2);
  return {
    page: whole(params.page) || 1,
    brand: str(params.brand),
    model: str(params.model),
    variant: str(params.variant),
    price_min: whole(params.price_min),
    price_max: whole(params.price_max),
    mileage_min: whole(params.mileage_min),
    mileage_max: whole(params.mileage_max),
    year_min: whole(params.year_min),
    year_max: whole(params.year_max),
    fuel: str(params.fuel),
    transmission: str(params.transmission),
    seller_type: str(params.seller_type),
    region: str(params.region),
    // En la dirección se llama `min_margin`, como en las búsquedas ya guardadas.
    min_net_margin: num(params.min_margin),
    min_days_on_sale: whole(params.min_days_on_sale),
    buyer: parseBuyer(params.comprador),
    price_dropped: params.price_dropped === "true" ? true : undefined,
    needs_review: params.needs_review === "true" ? true : undefined,
    sort_by,
    sort_order: sort_order ?? "desc",
  };
}

/**
 * La portada separa importar (resto de Europa, por defecto) de comprar en España.
 * Las búsquedas guardadas antiguas sin `region` siguen avisando de toda Europa.
 */
export function homeRegion(params: SearchParams): "EU" | "ES" {
  return str(params.region)?.toUpperCase() === "ES" ? "ES" : "EU";
}

/** Cambia de pestaña conservando el resto de filtros. */
export function regionHref(params: SearchParams, region: "EU" | "ES"): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    const text = str(value);
    if (key !== "page" && key !== "region" && text) query.set(key, text);
  }
  if (region === "ES") query.set("region", region);
  return query.size ? `/?${query}` : "/";
}

/**
 * La portada solo enseña anuncios activos; por defecto, solo oportunidades.
 * `backend/app/services/saved_search.py` traduce igual las búsquedas guardadas.
 */
export function parseHomeFilters(params: SearchParams): ListingFilters {
  const onlyDeals = params.gangas !== "no";
  return {
    ...parseFilters(params, "net_margin-desc"),
    region: homeRegion(params),
    status: "ACTIVE",
    only_clean: onlyDeals,
    only_opportunities: onlyDeals,
  };
}

export function pageHref(basePath: string, params: SearchParams, page: number): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    const text = str(value);
    if (key !== "page" && text) query.set(key, text);
  }
  query.set("page", String(page));
  return `${basePath}?${query}`;
}
