import { fmtMoney } from "@/lib/format";

export interface ValuePart {
  label: string;
  value: number;
  kind: "price" | "cost" | "margin";
}

const FILL = { price: "bg-chart-price", cost: "bg-chart-cost", margin: "bg-chart-margin" };

/**
 * Reparte el valor de un coche entre lo que cuesta y lo que queda de margen.
 * La escala empieza en cero, así que las longitudes son comparables.
 */
export function ValueBar({ parts, legend = false }: { parts: ValuePart[]; legend?: boolean }) {
  const shown = parts.filter((part) => part.value > 0);
  const total = shown.reduce((sum, part) => sum + part.value, 0);
  if (!total) return null;
  return (
    <div>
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
      {legend && (
        <ul className="mt-2 space-y-1 text-sm">
          {shown.map((part) => (
            <li key={part.label} className="flex items-center gap-2">
              <span aria-hidden="true" className={`size-2.5 rounded-sm ${FILL[part.kind]}`} />
              <span className="text-muted">{part.label}</span>
              <span className="ml-auto font-semibold tabular-nums">{fmtMoney(part.value)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
