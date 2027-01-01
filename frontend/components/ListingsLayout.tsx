import type { ReactNode } from "react";
import { RememberList } from "@/components/BackLink";
import { FilterForm, type FilterMode } from "@/components/FilterForm";
import { Page, PageHeader } from "@/components/ui";

/** Página de listado: título, filtros a la izquierda y resultados. */
export function ListingsLayout({
  title,
  intro,
  mode,
  children,
}: {
  title: string;
  intro: string;
  mode: FilterMode;
  children: ReactNode;
}) {
  return (
    <Page>
      <RememberList />
      <PageHeader title={title}>{intro}</PageHeader>
      <div className="grid items-start gap-6 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <aside aria-label="Filtros"><FilterForm mode={mode} /></aside>
        {children}
      </div>
    </Page>
  );
}
