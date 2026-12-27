"use client";

import { useCallback, useEffect, useState } from "react";
import { API_BASE_URL } from "@/lib/api";
import { buttonSecondary, DataList, DataRow, Notice, Panel } from "@/components/ui";
import { fmtDateTime, sourceLabel } from "@/lib/format";

interface LastRun {
  finished_at: string | null;
  listings: number | null;
  listings_created: number | null;
  error: string | null;
}

interface WorkerData {
  online: boolean;
  last_activity_at: string | null;
  sources: Record<string, LastRun | null>;
}

function runLabel(run: LastRun | null): string {
  if (!run?.finished_at) return "Sin búsquedas en los últimos 7 días";
  const when = fmtDateTime(run.finished_at);
  if (run.error) return `Falló el ${when}. El portal puede haberla bloqueado`;
  return `${run.listings ?? 0} anuncios, ${run.listings_created ?? 0} nuevos, el ${when}`;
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
      {error && <Notice tone="bad">No se puede consultar el estado. Inténtalo de nuevo dentro de unos segundos.</Notice>}
      {loading && !data && <Notice>Consultando el estado.</Notice>}
      {data && !error && (
        <Notice tone={data.online ? "good" : "warn"}>
          {data.last_activity_at
            ? `${data.online ? "El proceso está en marcha" : "El proceso lleva demasiado tiempo parado"}. Última actividad: ${fmtDateTime(data.last_activity_at)}.`
            : "El proceso no ha dado señales en los últimos 7 días."}
        </Notice>
      )}
      <button type="button" onClick={() => void refresh()} disabled={loading} className={buttonSecondary}>
        {loading ? "Comprobando…" : "Comprobar de nuevo"}
      </button>
      {data && !error && (
        <Panel title="Última búsqueda en cada portal">
          <DataList>
            {Object.entries(data.sources ?? {}).map(([source, run]) => (
              <DataRow key={source} label={sourceLabel(source)}>{runLabel(run)}</DataRow>
            ))}
          </DataList>
        </Panel>
      )}
    </div>
  );
}
