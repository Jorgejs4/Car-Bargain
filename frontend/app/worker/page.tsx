import type { Metadata } from "next";
import { WorkerStatus } from "@/components/WorkerStatus";
import { Page, PageHeader } from "@/components/ui";

export const metadata: Metadata = { title: "Tareas automáticas" };

export default function WorkerPage() {
  return (
    <Page width="narrow">
      <PageHeader title="Tareas automáticas">
        El proceso que busca anuncios, lee las fichas y calcula los valores cuatro veces al día.
      </PageHeader>
      <WorkerStatus />
    </Page>
  );
}
