"use client";

import { useState } from "react";
import { API_BASE_URL, type ListingStatus } from "@/lib/api";
import { STATUS_LABELS } from "@/lib/format";
import { controlClass, Field, Notice } from "@/components/ui";

export function StatusControl({ id, initial }: { id: number; initial: ListingStatus }) {
  const [status, setStatus] = useState(initial);
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  async function change(next: ListingStatus) {
    setState("saving");
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/listings/${id}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: next }),
      });
      if (!response.ok) throw new Error(`API ${response.status}`);
      setStatus(next);
      setState("saved");
    } catch {
      setState("error");
    }
  }

  return (
    <div className="space-y-3">
      <Field label="Corregir el estado del anuncio">
        <select value={status} disabled={state === "saving"} onChange={(e) => void change(e.target.value as ListingStatus)} className={controlClass}>
          {Object.entries(STATUS_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </Field>
      {state === "saved" && <Notice tone="good">Estado guardado.</Notice>}
      {state === "error" && <Notice tone="bad">No se pudo cambiar el estado. Inténtalo de nuevo.</Notice>}
    </div>
  );
}
