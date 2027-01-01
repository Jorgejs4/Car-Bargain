import type { Buyer } from "@/lib/buyers";
export type ListingStatus = "ACTIVE" | "STALE" | "REMOVED" | "SOLD";
export type ListingStatusFilter = ListingStatus | "ALL";

export type ListingEventType =
  | "LISTED"
  | "PRICE_CHANGED"
  | "DESCRIPTION_CHANGED"
  | "MILEAGE_CHANGED"
  | "STATUS_CHANGED"
  | "REMOVED"
  | "REAPPEARED";

export interface ListingListItem {
  id: number;
  source: string;
  source_listing_id: string;
  url: string | null;
  seller_type: string | null;
  country: string | null;
  status: ListingStatus;
  is_historical: boolean;
  brand: string | null;
  model: string | null;
  variant: string | null;
  generation: string | null;
  year: number | null;
  fuel: string | null;
  transmission: string | null;
  power_kw: number | null;
  title: string | null;
  /** Al contado. */
  price: number | null;
  /** Precio publicado cuando exige financiar; null si es el de contado. */
  financed_price: number | null;
  currency: string | null;
  mileage: number | null;
  image_urls: string[];
  comparison_count: number;
  archive_reason: string | null;
  condition_signals: Record<string, unknown> | null;
  photo_signals: Record<string, unknown> | null;
  text_signals: Record<string, unknown> | null;
  needs_review: boolean;
  risk_score: number | null;
  bargain_score: number | null;
  absolute_margin: number | null;
  predicted_price: number | null;
  predicted_price_es: number | null;
  cross_border_margin: number | null;
  /** Venta en España - compra - importación. */
  margin: number | null;
  /** Margen menos IVA, puesta a punto, garantía y gastos de venta. */
  net_margin: number | null;
  /** Perfil de comprador para el que están calculados `net_margin` y `roi`. */
  buyer: Buyer;
  /** Margen neto sobre la compra más la importación. */
  roi: number | null;
  cross_border_score: number | null;
  estimated_import_cost: number | null;
  total_cost_es: number | null;
  first_seen_at: string;
  last_seen_at: string | null;
  /** Fecha de publicación según el portal; null si no la da. */
  published_at: string | null;
  days_on_sale: number;
  initial_price: number | null;
  /** Lo que ha bajado desde el primer precio visto; null si no ha bajado. */
  price_drop: number | null;
}

export interface VehicleRead {
  id: number;
  brand: string;
  model: string | null;
  generation: string | null;
  variant: string | null;
  year: number | null;
  registration_date: string | null;
  fuel: string | null;
  transmission: string | null;
  drivetrain: string | null;
  power_kw: number | null;
  engine_cc: number | null;
  co2_g_km: number | null;
  body_type: string | null;
  created_at: string;
  updated_at: string;
}

export interface ListingSnapshotRead {
  id: number;
  listing_id: number;
  scraped_at: string;
  price: number | null;
  currency: string | null;
  mileage: number | null;
  title: string | null;
  description: string | null;
  seller_comment: string | null;
  seller_type: string | null;
  location: string | null;
  condition_signals: Record<string, unknown> | null;
  created_at: string;
}

export interface ListingEventRead {
  id: number;
  listing_id: number;
  event_type: ListingEventType;
  event_timestamp: string;
  old_value: Record<string, unknown> | null;
  new_value: Record<string, unknown> | null;
}

export interface PhotoAnalysisRead {
  id: number;
  listing_id: number;
  image_url: string;
  local_path: string | null;
  label: string | null;
  probability: number | null;
  model_version: string | null;
  analyzed_at: string;
  created_at: string;
}

export interface ListingDetail extends ListingListItem {
  vehicle: VehicleRead | null;
  current_snapshot: ListingSnapshotRead | null;
  snapshots: ListingSnapshotRead[];
  events: ListingEventRead[];
  photo_analyses: PhotoAnalysisRead[];
  import_breakdown: ImportBreakdown | null;
  market_analysis: MarketAnalysis | null;
  market: MarketStats | null;
  /** Datos de partida del precio máximo de compra; no viene en los históricos. */
  offer?: OfferTerms | null;
  /** Otros países donde se anuncia este mismo coche. */
  also_listed_in: { country: string; id: number; url: string | null }[];
}

export interface MarketValue {
  value: number;
  /** Precio para competir; null si no hay datos para fiarse de él. */
  sale_value?: number | null;
  comparables: number;
  confidence: "high" | "medium";
  countries: number;
}

export interface ImportDestination {
  country: string;
  sale_value: number;
  comparables: number;
  confidence: "high" | "medium";
  /** false: país sin impuestos modelados o falta un dato del coche; no hay coste ni margen. */
  costs_known: boolean;
  import_cost: number | null;
  total_cost: number | null;
  margin: number | null;
  roi: number | null;
}

export type MarketWarning = "suspicious_price" | "auction" | "new_vehicle_vat" | "unregistered" | "unknown_co2" | "old_tax_rules";

export interface MarketAnalysis {
  excluded: "problem" | "impossible_price" | null;
  markets: Record<string, MarketValue>;
  europe: MarketValue | null;
  /** Países de más barato a más caro. */
  cheapest: string[];
  own_value: number | null;
  own_basis: "local" | "europe" | null;
  repair: { cost: number; damages: string[] };
  destinations: ImportDestination[];
  /** Gastos de revenderlo en España; null si no hay margen calculado. */
  resale_costs?: {
    vat: number; preparation: number; warranty: number; selling: number; total: number;
    transfer_tax?: number; income_tax?: number; vat_refund?: number;
  } | null;
  warnings: MarketWarning[];
  /** Lo que suben o bajan las fotos el valor frente a la mediana del modelo (0,05 = 5 %). */
  photo_effect?: number | null;
}

export interface ImportBreakdown {
  source_country: string;
  transport_cost: number;
  registration_tax: number;
  itv_inspection: number;
  registration_fees: number;
  total_import_cost: number;
  total_cost_es: number;
  rules_version: string;
}

export interface PricePoint {
  scraped_at: string;
  price: number | null;
  currency: string | null;
  mileage: number | null;
}

export interface VehicleDetail extends VehicleRead {
  listings: ListingListItem[];
}

export interface VehicleHistoryEntry {
  listing_id: number;
  source: string;
  source_listing_id: string;
  url: string | null;
  status: string;
  snapshots: PricePoint[];
}

export interface MarketStats {
  vehicle_id: number;
  count: number;
  min_price: number | null;
  p10: number | null;
  p50: number | null;
  p90: number | null;
  max_price: number | null;
  mean_price: number | null;
  currency: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface ListingFilters {
  page?: number;
  page_size?: number;
  status?: ListingStatusFilter;
  brand?: string;
  model?: string;
  variant?: string;
  country?: string;
  region?: string;
  price_min?: number;
  price_max?: number;
  mileage_max?: number;
  mileage_min?: number;
  year_min?: number;
  year_max?: number;
  fuel?: string;
  transmission?: string;
  seller_type?: string;
  source?: string;
  needs_review?: boolean;
  only_clean?: boolean;
  min_bargain_score?: number;
  min_absolute_margin?: number;
  min_cross_border_margin?: number;
  min_net_margin?: number;
  only_opportunities?: boolean;
  buyer?: Buyer;
  buyer_region?: string;
  min_days_on_sale?: number;
  price_dropped?: boolean;
  sort_by?: string;
  sort_order?: string;
}

const CANONICAL_API_BASE_URL =
  "https://p01--car-bargains-backend-service--g8btymwgmj8f.code.run";
// El backend público no lleva el sufijo `/api`: las rutas lo añaden abajo.
// Se mantiene fijo para evitar que una variable de Vercel mal formada
// convierta `/api/v1/listings` en una ruta 404.
// Solo `next dev` puede apuntar a otra API, para probar sin tocar producción.
const LOCAL_API_BASE_URL =
  process.env.NODE_ENV === "development" ? process.env.NEXT_PUBLIC_API_URL : undefined;
const PUBLIC_API_BASE_URL = LOCAL_API_BASE_URL || CANONICAL_API_BASE_URL;
const SERVER_API_BASE_URL = PUBLIC_API_BASE_URL;
const normalizeApiBaseUrl = (value: string) =>
  /^https?:\/\//i.test(value) ? value : `https://${value}`;
export const API_BASE_URL =
  normalizeApiBaseUrl(
    typeof window === "undefined" ? SERVER_API_BASE_URL : PUBLIC_API_BASE_URL,
  );

const TOKEN_KEY = "carbargains_token";
/** Se emite al entrar o salir para que la página se actualice sin recargar. */
export const SESSION_EVENT = "carbargains:session";

function setToken(token: string | null): void {
  if (token) window.localStorage.setItem(TOKEN_KEY, token);
  else window.localStorage.removeItem(TOKEN_KEY);
  window.dispatchEvent(new Event(SESSION_EVENT));
}

export function hasSession(): boolean {
  return window.localStorage.getItem(TOKEN_KEY) !== null;
}

async function getJson<T>(path: string, init?: RequestInit | AbortSignal): Promise<T> {
  const opts: RequestInit = init instanceof AbortSignal
    ? { signal: init }
    : (init ?? {});
  const token = typeof window !== "undefined" ? window.localStorage.getItem(TOKEN_KEY) : null;
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...opts,
    cache: "no-store",
    headers: { Accept: "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(opts.headers ?? {}) },
  });
  if (!res.ok) {
    // La sesión ha caducado: se cierra para volver a pedirla.
    if (res.status === 401 && token) logout();
    throw new Error(`API ${res.status} en ${path}`);
  }
  // Las eliminaciones responden 204, sin contenido.
  return res.status === 204 ? (undefined as T) : (res.json() as Promise<T>);
}

function buildQuery(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

export interface HealthStatus {
  database: string;
  redis: string;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthStatus> {
  return getJson<HealthStatus>(`/health`, signal);
}

export async function fetchListings(
  filters: ListingFilters = {},
  signal?: AbortSignal
): Promise<Page<ListingListItem>> {
  return getJson<Page<ListingListItem>>(
    `/api/v1/listings${buildQuery(filters)}`,
    signal
  );
}

/** Cuándo se vio por última vez un anuncio activo: la fecha de los datos. */
export async function fetchDataDate(): Promise<{ iso: string; old: boolean } | null> {
  const page = await fetchListings({ status: "ACTIVE", sort_by: "last_seen", sort_order: "desc", page_size: 1 });
  const iso = page.items[0]?.last_seen_at;
  // Los portales se leen varias veces al día: pasado un día sin datos nuevos, algo se ha parado.
  return iso ? { iso, old: Date.now() - new Date(iso).getTime() > 24 * 60 * 60 * 1000 } : null;
}

export async function fetchHistoricalListings(
  filters: ListingFilters = {},
  signal?: AbortSignal
): Promise<Page<ListingListItem>> {
  return getJson<Page<ListingListItem>>(
    `/api/v1/listings/historical${buildQuery(filters)}`,
    signal
  );
}

export async function fetchListingDetail(
  id: number,
  buyer?: Buyer,
  region?: string,
  signal?: AbortSignal
): Promise<ListingDetail> {
  return getJson<ListingDetail>(`/api/v1/listings/${id}${buildQuery({ buyer, buyer_region: region })}`, signal);
}

export interface ComparableCar {
  id: number;
  year: number;
  mileage: number | null;
  version: string | null;
  price: number;
  seller_type: string | null;
}

export interface Comparables {
  /** El precio se aprende de todo el modelo, no solo de los coches que se listan. */
  learned: boolean;
  markets: Record<string, { total: number; cars: ComparableCar[] }>;
}

export async function fetchComparables(id: number): Promise<Comparables> {
  return getJson<Comparables>(`/api/v1/listings/${id}/comparables`);
}

export async function fetchVehicleDetail(
  id: number,
  signal?: AbortSignal
): Promise<VehicleDetail> {
  return getJson<VehicleDetail>(`/api/v1/vehicles/${id}`, signal);
}

export async function fetchVehicleHistory(
  id: number,
  signal?: AbortSignal
): Promise<VehicleHistoryEntry[]> {
  return getJson<VehicleHistoryEntry[]>(`/api/v1/vehicles/${id}/history`, signal);
}

export async function fetchVehicleMarket(
  id: number,
  signal?: AbortSignal
): Promise<MarketStats> {
  return getJson<MarketStats>(`/api/v1/vehicles/${id}/market`, signal);
}

export interface ModelCount {
  brand: string;
  model: string | null;
  count: number;
}

/** Anuncios por marca y modelo (en minúsculas) con el resto de filtros puestos. */
export async function fetchModelCounts(filters: ListingFilters, historical: boolean): Promise<ModelCount[]> {
  const rest = { ...filters, page: undefined, sort_by: undefined, sort_order: undefined, brand: undefined, model: undefined, variant: undefined, status: undefined };
  return getJson<ModelCount[]>(`/api/v1/listings/counts${buildQuery({ ...rest, historical: historical || undefined })}`);
}

export async function fetchBrands(
  signal?: AbortSignal
): Promise<string[]> {
  return getJson<string[]>("/api/v1/vehicles/brands", signal);
}

export async function fetchModels(
  brand: string,
  signal?: AbortSignal
): Promise<string[]> {
  return getJson<string[]>(`/api/v1/vehicles/models?brand=${encodeURIComponent(brand)}`, signal);
}

export interface AuthUser {
  id: number;
  email: string;
  created_at: string;
}

interface AuthResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export async function login(email: string, password: string): Promise<AuthResponse> {
  const result = await getJson<AuthResponse>("/api/v1/auth/login", {
    method: "POST", body: JSON.stringify({ email, password }), headers: { "Content-Type": "application/json" },
  });
  setToken(result.access_token);
  return result;
}

export async function register(email: string, password: string): Promise<AuthResponse> {
  const result = await getJson<AuthResponse>("/api/v1/auth/register", {
    method: "POST", body: JSON.stringify({ email, password }), headers: { "Content-Type": "application/json" },
  });
  setToken(result.access_token);
  return result;
}

export async function fetchGoogleClientId(): Promise<string | null> {
  return (await getJson<{ client_id: string | null }>("/api/v1/auth/google")).client_id;
}

export async function loginWithGoogle(credential: string): Promise<AuthResponse> {
  const result = await getJson<AuthResponse>("/api/v1/auth/google", {
    method: "POST", body: JSON.stringify({ credential }), headers: { "Content-Type": "application/json" },
  });
  setToken(result.access_token);
  return result;
}

export async function fetchMe(): Promise<AuthUser> {
  return getJson<AuthUser>("/api/v1/auth/me");
}

export function logout(): void {
  setToken(null);
}

export async function fetchVariants(
  brand: string,
  model: string,
  signal?: AbortSignal
): Promise<string[]> {
  return getJson<string[]>(
    `/api/v1/vehicles/variants?brand=${encodeURIComponent(brand)}&model=${encodeURIComponent(model)}`,
    signal,
  );
}

export interface AlertPreferences {
  id?: number;
  user_key?: string;
  max_purchase_price: number | null;
  max_total_cost: number | null;
  min_profit: number | null;
  min_roi: number | null;
  min_bargain_score: number | null;
  max_risk_score: number | null;
  brands: string[] | null;
  fuel: string | null;
  transmission: string | null;
  max_mileage: number | null;
  year_min: number | null;
  region: string | null;
  notify_web: boolean;
  notify_email: boolean;
}

export async function fetchPreferences(signal?: AbortSignal): Promise<AlertPreferences> {
  return getJson<AlertPreferences>("/api/v1/users/me/preferences", signal);
}

export async function savePreferences(payload: AlertPreferences): Promise<AlertPreferences> {
  return getJson<AlertPreferences>("/api/v1/users/me/preferences", {
    method: "PUT",
    body: JSON.stringify(payload),
    headers: { "Content-Type": "application/json" },
  });
}

export async function evaluateAlerts(): Promise<{checked: number; matched: number; notified: number; deduped: number}> {
  return getJson("/api/v1/users/me/preferences/evaluate", { method: "POST" });
}

export interface NotificationItem {
  id: number;
  listing_id: number;
  title: string;
  body: Record<string, unknown> | null;
  status: string;
  created_at: string;
}

export async function fetchNotifications(unread = false): Promise<NotificationItem[]> {
  return getJson<NotificationItem[]>(`/api/v1/users/me/notifications?unread=${unread}`);
}

export async function markNotificationRead(id: number): Promise<void> {
  await getJson(`/api/v1/users/me/notifications/${id}/read`, { method: "POST" });
}

export async function fetchPushKey(): Promise<string> {
  return (await getJson<{ public_key: string }>("/api/v1/users/me/push/key")).public_key;
}

function postPush<T>(path: string, payload?: unknown): Promise<T> {
  return getJson<T>(`/api/v1/users/me/push/${path}`, {
    method: "POST",
    body: payload === undefined ? undefined : JSON.stringify(payload),
    headers: { "Content-Type": "application/json" },
  });
}

export const savePushSubscription = (subscription: PushSubscriptionJSON) => postPush<void>("subscriptions", subscription);
export const deletePushSubscription = (endpoint: string) => postPush<void>("unsubscribe", { endpoint });
export const sendTestPush = () => postPush<{ sent: number }>("test");

export interface FavoriteItem {
  id: number;
  listing_id: number;
  created_at: string;
}

export interface SavedSearchItem {
  id: number;
  name: string;
  filters: Record<string, string | number | boolean>;
  notify: boolean;
  created_at: string;
  updated_at: string;
}

export async function fetchFavorites(): Promise<FavoriteItem[]> {
  return getJson<FavoriteItem[]>("/api/v1/users/me/favorites");
}

export async function addFavorite(listingId: number): Promise<FavoriteItem> {
  return getJson<FavoriteItem>(`/api/v1/users/me/favorites/${listingId}`, { method: "POST" });
}

export async function removeFavorite(listingId: number): Promise<void> {
  await getJson(`/api/v1/users/me/favorites/${listingId}`, { method: "DELETE" });
}

export async function fetchSavedSearches(): Promise<SavedSearchItem[]> {
  return getJson<SavedSearchItem[]>("/api/v1/users/me/saved-searches");
}

export async function saveSearch(
  name: string,
  filters: Record<string, string | number | boolean>,
): Promise<SavedSearchItem> {
  return getJson<SavedSearchItem>("/api/v1/users/me/saved-searches", {
    method: "POST",
    body: JSON.stringify({ name, filters }),
    headers: { "Content-Type": "application/json" },
  });
}

export async function setSearchAlerts(id: number, notify: boolean): Promise<SavedSearchItem> {
  return getJson<SavedSearchItem>(`/api/v1/users/me/saved-searches/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ notify }),
    headers: { "Content-Type": "application/json" },
  });
}

export async function deleteSavedSearch(id: number): Promise<void> {
  await getJson(`/api/v1/users/me/saved-searches/${id}`, { method: "DELETE" });
}

export type CostName = "transport" | "inspection" | "fees" | "preparation" | "warranty" | "selling";

export interface OfferTerms {
  /** País donde se compra. */
  country: string;
  /** Venta prudente en España; null si no hay datos para fiarse. */
  sale_price: number | null;
  /** Gastos que el vendedor cobra aparte del precio. */
  seller_fees: number;
  target_profit: number;
  /** Impuesto de matriculación como fracción del precio de compra. */
  registration_tax_rate: number;
  vat_rate: number;
  transfer_tax_rate: number;
  /** Comunidad con la que se publican las oportunidades; "" si no hay ninguna. */
  region: string;
  regions: { code: string; name: string; rate: number; official: boolean; registration_tax_rate: number }[];
  /** Escala del IRPF: [hasta cuánto, tipo]; el último tramo no tiene tope. */
  income_tax_scale: [number | null, number][];
  /** Perfil con el que se publican las oportunidades. */
  buyer: Buyer;
  /** IVA del país de compra; null si el régimen del vendedor no cambia la cuenta. */
  origin_vat_rate: number | null;
  costs: Record<CostName, number>;
}

export interface ValuationRequest {
  brand: string;
  model: string;
  year: number;
  mileage: number;
  fuel: string;
  country: string;
  price?: number;
  version?: string;
  transmission: string;
  power_kw: number;
  co2_g_km?: number;
}

export interface ValuationResult {
  analysis: MarketAnalysis;
  offer: OfferTerms;
}

export async function valueCar(car: ValuationRequest): Promise<ValuationResult> {
  return getJson<ValuationResult>("/api/v1/valuation", {
    method: "POST", body: JSON.stringify(car), headers: { "Content-Type": "application/json" },
  });
}
