/** Perfiles de comprador; los mismos que `backend/app/engines/resale_costs.py`. */
export const BUYERS = {
  particular: "Particular",
  professional: "Autónomo o empresa con NIF-IVA",
  professional_no_vat_id: "Autónomo o empresa sin NIF-IVA",
} as const;

export type Buyer = keyof typeof BUYERS;

export const BUYER_OPTIONS = Object.entries(BUYERS).map(([value, label]) => ({ value, label }));

export function parseBuyer(value: unknown): Buyer | undefined {
  return typeof value === "string" && Object.hasOwn(BUYERS, value) ? (value as Buyer) : undefined;
}
