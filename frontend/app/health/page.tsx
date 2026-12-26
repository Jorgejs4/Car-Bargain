import type { Metadata } from "next";
import { fetchHealth } from "@/lib/api";
import { DataList, DataRow, Notice, Page, PageHeader, Panel, Tag } from "@/components/ui";

export const metadata: Metadata = { title: "Estado del sistema" };
export const dynamic = "force-dynamic";

export default async function HealthPage() {
  const health = await fetchHealth().catch(() => null);
  const ok = health?.database === "ok" && health?.redis === "ok";

  return (
    <Page width="narrow">
      <PageHeader title="Estado del sistema">Comprobación en directo de los servicios que usa la web.</PageHeader>
      {!health ? (
        <Notice tone="bad">La API no responde. Vuelve a intentarlo dentro de unos minutos.</Notice>
      ) : (
        <>
          <Notice tone={ok ? "good" : "bad"}>{ok ? "Todo funciona." : "Algún servicio no responde."}</Notice>
          <Panel>
            <DataList>
              <DataRow label="Base de datos"><ServiceStatus value={health.database} /></DataRow>
              <DataRow label="Cola de tareas (Redis)"><ServiceStatus value={health.redis} /></DataRow>
            </DataList>
          </Panel>
        </>
      )}
    </Page>
  );
}

function ServiceStatus({ value }: { value: string }) {
  return value === "ok" ? <Tag tone="good">Funciona</Tag> : <Tag tone="bad">Falla: {value}</Tag>;
}
