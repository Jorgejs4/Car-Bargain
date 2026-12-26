import type { ListingListItem } from "@/lib/api";

type Signals = Pick<ListingListItem, "text_signals" | "condition_signals">;

/** El análisis del anuncio manda; el del snapshot solo suple su ausencia. */
function sellerSignals({ text_signals, condition_signals }: Signals) {
  return text_signals ?? condition_signals;
}

export function hasSellerProblem(listing: Signals): boolean {
  return sellerSignals(listing)?.has_problem === true;
}

export function sellerProblems(listing: Signals): string[] {
  return (sellerSignals(listing)?.problem_types as string[] | undefined) ?? [];
}

/** Solo afirma que no hay averías si se ha leído el texto del vendedor. */
export function conditionLabel(listing: Signals): string {
  if (hasSellerProblem(listing)) return "posible avería";
  if (listing.text_signals?.detail_fetched !== true) return "análisis pendiente";
  return listing.text_signals.description_available === true
    ? "sin averías declaradas"
    : "vendedor sin descripción";
}
