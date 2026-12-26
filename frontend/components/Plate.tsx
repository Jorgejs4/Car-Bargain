import { countryName, plateCode } from "@/lib/format";

/** Banda azul de la matrícula europea con el distintivo del país. */
export function Plate({ country, size = "md" }: { country: string; size?: "sm" | "md" }) {
  const box = size === "sm" ? "h-6 w-5 text-[11px]" : "h-9 w-7 text-sm";
  const stars = size === "sm" ? "size-2.5" : "size-3.5";
  return (
    <span
      role="img"
      aria-label={countryName(country)}
      title={countryName(country)}
      className={`inline-flex shrink-0 flex-col items-center justify-between rounded-sm bg-plate py-0.5 leading-none font-bold text-white ${box}`}
    >
      <Stars className={stars} />
      <span aria-hidden="true">{plateCode(country)}</span>
    </span>
  );
}

export function Stars({ className }: { className: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
      {Array.from({ length: 12 }, (_, i) => {
        const angle = (i * Math.PI) / 6;
        return (
          <circle
            key={i}
            cx={(12 + 9 * Math.sin(angle)).toFixed(2)}
            cy={(12 - 9 * Math.cos(angle)).toFixed(2)}
            r="1.9"
            fill="#ffcc00"
          />
        );
      })}
    </svg>
  );
}
