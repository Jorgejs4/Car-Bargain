import type { ListingFilters } from "@/lib/api";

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

/** Filtros comunes de los listados. Cada página añade los suyos. */
export function parseFilters(params: SearchParams, defaultSort: string): ListingFilters {
  const [sort_by, sort_order] = (str(params.sort) ?? defaultSort).split("-", 2);
  return {
    page: num(params.page) ?? 1,
    brand: str(params.brand),
    model: str(params.model),
    variant: str(params.variant),
    price_min: num(params.price_min),
    price_max: num(params.price_max),
    mileage_min: num(params.mileage_min),
    mileage_max: num(params.mileage_max),
    year_min: num(params.year_min),
    year_max: num(params.year_max),
    fuel: str(params.fuel),
    transmission: str(params.transmission),
    seller_type: str(params.seller_type),
    region: str(params.region),
    min_margin: num(params.min_margin),
    needs_review: params.needs_review === "true" ? true : undefined,
    sort_by,
    sort_order: sort_order ?? "desc",
  };
}

/** Una oportunidad tiene que dejar dinero, aunque el filtro pida menos. */
export function profitable(minMargin: number | undefined): number {
  return Math.max(minMargin ?? 1, 1);
}

/** La portada solo enseña anuncios activos; por defecto, solo oportunidades. */
export function parseHomeFilters(params: SearchParams): ListingFilters {
  const onlyDeals = params.gangas !== "no";
  return {
    ...parseFilters(params, "margin-desc"),
    status: "ACTIVE",
    only_clean: onlyDeals,
    ...(onlyDeals ? { min_margin: profitable(num(params.min_margin)) } : {}),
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
