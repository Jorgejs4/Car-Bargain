import type { Metadata } from "next";
import { ValuationForm } from "@/components/ValuationForm";
import { Page, PageHeader } from "@/components/ui";

export const metadata: Metadata = { title: "Valorar un coche" };

export default function ValuationPage() {
  return (
    <Page width="narrow">
      <PageHeader title="Valorar un coche">
        Mete los datos de un coche que hayas visto y te decimos por cuánto se vendería en España y cuánto pagar como máximo.
      </PageHeader>
      <ValuationForm />
    </Page>
  );
}
