"use client";

import { useEffect, useState } from "react";
import { sendTestPush } from "@/lib/api";
import { disablePush, enablePush, pushState, type PushState } from "@/lib/push";
import { buttonPrimary, buttonSecondary, Notice, Panel } from "@/components/ui";

const EXPLANATION: Record<PushState, string> = {
  on: "Este móvil recibirá un resumen cuando haya novedades, como mucho uno cada seis horas.",
  off: "Recibe un aviso en este móvil cuando haya coches nuevos para ti, sin abrir la web. Es gratis.",
  denied: "Has bloqueado las notificaciones de esta web. Permítelas en los ajustes del navegador y vuelve aquí.",
  install: "En iPhone: toca Compartir, «Añadir a pantalla de inicio», abre CarBargains desde ese icono y vuelve a esta página.",
  unsupported: "Este navegador no permite avisos. Prueba desde Chrome o Safari en el móvil.",
};

export function PushPanel() {
  const [state, setState] = useState<PushState | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "good" | "bad"; text: string } | null>(null);

  useEffect(() => {
    pushState()
      .then(setState)
      .catch(() => setState("off"));
  }, []);

  async function run(action: () => Promise<{ state?: PushState; text?: string }>, failure: string) {
    setBusy(true);
    setMessage(null);
    try {
      const result = await action();
      if (result.state) setState(result.state);
      if (result.text) setMessage({ tone: "good", text: result.text });
    } catch {
      setMessage({ tone: "bad", text: failure });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Avisos en este móvil">
      <p className="mb-4 text-sm text-muted">{state ? EXPLANATION[state] : "Cargando…"}</p>
      <div className="flex flex-wrap gap-3">
        {state === "off" && (
          <button type="button" disabled={busy} className={buttonPrimary} onClick={() => void run(async () => ({ state: await enablePush() }), "No se pudieron activar los avisos. Inténtalo de nuevo.")}>
            {busy ? "Activando…" : "Activar avisos"}
          </button>
        )}
        {state === "on" && (
          <>
            <button type="button" disabled={busy} className={buttonSecondary} onClick={() => void run(async () => {
              if ((await sendTestPush()).sent === 0) throw new Error("sin dispositivos");
              return { text: "Aviso de prueba enviado." };
            }, "No se pudo enviar la prueba.")}>
              Enviar prueba
            </button>
            <button type="button" disabled={busy} className={buttonSecondary} onClick={() => void run(async () => {
              await disablePush();
              return { state: "off" };
            }, "No se pudieron desactivar los avisos.")}>
              Desactivar
            </button>
          </>
        )}
      </div>
      {message && <div className="mt-4"><Notice tone={message.tone}>{message.text}</Notice></div>}
    </Panel>
  );
}
