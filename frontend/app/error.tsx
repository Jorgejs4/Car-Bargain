"use client";

import { buttonPrimary, EmptyState, Page } from "@/components/ui";

export default function ErrorPage({ retry }: { error: Error & { digest?: string }; retry: () => void }) {
  return (
    <Page>
      <EmptyState title="No se pudieron cargar los datos">
        <p>La API no ha respondido. Suele resolverse en unos segundos.</p>
        <button type="button" onClick={() => retry()} className={`${buttonPrimary} mt-5`}>Reintentar</button>
      </EmptyState>
    </Page>
  );
}
