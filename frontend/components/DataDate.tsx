import { Notice } from "@/components/ui";
import { fmtDateTime } from "@/lib/format";

export function DataDate({ iso, old }: { iso: string; old: boolean }) {
  const text = `Datos actualizados el ${fmtDateTime(iso)}.`;
  if (!old) return <p className="text-sm text-muted">{text}</p>;
  return <Notice tone="bad">{text} Algunos coches pueden haberse vendido o haber cambiado de precio.</Notice>;
}
