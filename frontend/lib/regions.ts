/** Comunidades; los códigos de `backend/app/engines/resale_costs.py`. */
export const REGIONS = {
  AN: "Andalucía", AR: "Aragón", AS: "Asturias", IB: "Illes Balears", CN: "Canarias", CB: "Cantabria",
  CM: "Castilla-La Mancha", CL: "Castilla y León", CT: "Cataluña", CE: "Ceuta", VC: "Comunitat Valenciana",
  EX: "Extremadura", GA: "Galicia", RI: "La Rioja", MD: "Madrid", ML: "Melilla", MC: "Murcia",
  NC: "Navarra", PV: "País Vasco",
} as const;

/** La elección se guarda en una cookie para que las páginas ya salgan calculadas. */
export const REGION_COOKIE = "comunidad";
export const DEFAULT_REGION = "AN";

export function parseRegion(value: unknown): string | undefined {
  return typeof value === "string" && Object.hasOwn(REGIONS, value) ? value : undefined;
}
