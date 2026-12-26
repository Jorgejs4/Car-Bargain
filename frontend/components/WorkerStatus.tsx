"use client";

import { useCallback, useEffect, useState } from "react";
import { API_BASE_URL } from "@/lib/api";
import { buttonSecondary, DataList, DataRow, Notice, Panel } from "@/components/ui";

interface WorkerData {
  online: boolean;
  active: Record<string, number>;
  queued: Record<string, number>;
  scheduled: Record<string, number>;
}

export function WorkerStatus() {
  const [data, setData] = useState<WorkerData | null>(null);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(false);
    try {
      const response = await fetch(`${API_BASE_URL}/internal/worker-status`, { cache: "no-store" });
      if (!response.ok) throw new Error(`API ${response.status}`);
      setData(await response.json());
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => { void refresh(); }, 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  return (
    <div className="space-y-4">
      {error && <Notice tone="bad">La API no responde. Inténtalo de nuevo dentro de unos segundos.</Notice>}
      {loading && !data && <Notice>Preguntando al proceso. Puede tardar unos 10 segundos.</Notice>}
      {data && !error && (
        <Notice tone={data.online ? "good" : "warn"}>
          {data.online
            ? "El proceso está en marcha."
            : "El proceso no ha contestado a tiempo. Puede estar en marcha: vuelve a comprobarlo dentro de un minuto."}
        </Notice>
      )}
      <button type="button" onClick={() => void refresh()} disabled={loading} className={buttonSecondary}>
        {loading ? "Comprobando…" : "Comprobar de nuevo"}
      </button>
      {data?.online && (
        <>
          <Tasks title="En ejecución" tasks={data.active} empty="Ninguna tarea en ejecución." />
          <Tasks title="En espera" tasks={{ ...data.queued, ...data.scheduled }} empty="Ninguna tarea en espera." />
        </>
      )}
    </div>
  );
}

function Tasks({ title, tasks, empty }: { title: string; tasks: Record<string, number>; empty: string }) {
  const entries = Object.entries(tasks);
  return (
    <Panel title={title}>
      {entries.length ? (
        <DataList>{entries.map(([name, count]) => <DataRow key={name} label={name}>{count}</DataRow>)}</DataList>
      ) : (
        <p className="text-sm text-muted">{empty}</p>
      )}
    </Panel>
  );
}
