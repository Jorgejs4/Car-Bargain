import Link from "next/link";
import type { ReactNode } from "react";
import type { ListingListItem, Page } from "@/lib/api";
import { pageHref, type SearchParams } from "@/lib/filters";
import { ListingRow, type ListingFocus } from "@/components/ListingRow";
import { SortSelect } from "@/components/SortSelect";
import { buttonSecondary } from "@/components/ui";

export function ListingList({ items, focus }: { items: ListingListItem[]; focus?: ListingFocus }) {
  return (
    <ul className="space-y-3">
      {items.map((listing) => <li key={listing.id}><ListingRow listing={listing} focus={focus} /></li>)}
    </ul>
  );
}

export function ListingResults({
  data,
  basePath,
  params,
  defaultSort,
  focus,
  empty,
}: {
  data: Page<ListingListItem>;
  basePath: string;
  params: SearchParams;
  defaultSort: string;
  focus?: ListingFocus;
  empty: ReactNode;
}) {
  return (
    <section aria-label="Resultados" className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="font-semibold">
          {data.total.toLocaleString("es-ES", { useGrouping: "always" })} {data.total === 1 ? "coche" : "coches"}
        </p>
        <SortSelect defaultSort={defaultSort} />
      </div>
      {data.items.length === 0 ? empty : <ListingList items={data.items} focus={focus} />}
      {data.pages > 1 && (
        <nav aria-label="Páginas" className="flex items-center justify-center gap-4 pt-4">
          {data.page > 1 && <Link href={pageHref(basePath, params, data.page - 1)} className={buttonSecondary}>Anterior</Link>}
          <span className="text-sm text-muted">Página {data.page} de {data.pages}</span>
          {data.page < data.pages && <Link href={pageHref(basePath, params, data.page + 1)} className={buttonSecondary}>Siguiente</Link>}
        </nav>
      )}
    </section>
  );
}
