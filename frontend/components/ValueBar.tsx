import { fmtMoney } from "@/lib/format";

export interface ValuePart {
  label: string;
  value: number;
  kind: "price" | "cost" | "resale" | "margin";
}

const FILL = { price: "bg-chart-price", cost: "bg-chart-cost", resale: "bg-chart-cost/50", margin: "bg-chart-margin" };

/**
 * Reparte el valor de un coche entre lo que cuesta y lo que queda de margen.
 * La escala empieza en cero, así que las longitudes son comparables.
 */
export function ValueBar({ parts }: { parts: ValuePart[] }) {
  const shown = parts.filter((part) => part.value > 0);
  const total = shown.reduce((sum, part) => sum + part.value, 0);
  if (!total) return null;
  return (
    <div
      role="img"
      aria-label={shown.map((part) => `${part.label}: ${fmtMoney(part.value)}`).join(", ")}
      className="flex h-2 gap-0.5 overflow-hidden rounded-full"
    >
      {shown.map((part) => (
        <span
          key={part.label}
          title={`${part.label}: ${fmtMoney(part.value)}`}
          className={FILL[part.kind]}
          style={{ width: `${(part.value / total) * 100}%` }}
        />
      ))}
    </div>
  );
}
