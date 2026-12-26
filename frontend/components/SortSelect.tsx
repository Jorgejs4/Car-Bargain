"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { controlClass } from "@/components/ui";

const SORT_OPTIONS = [
  { value: "absolute_margin-desc", label: "Mayor margen en euros" },
  { value: "bargain-desc", label: "Mayor margen en porcentaje" },
  { value: "cross_border-desc", label: "Mayor margen de importación" },
  { value: "total_cost-asc", label: "Menor coste en España" },
  { value: "price-asc", label: "Precio más bajo" },
  { value: "price-desc", label: "Precio más alto" },
  { value: "mileage-asc", label: "Menos kilómetros" },
  { value: "mileage-desc", label: "Más kilómetros" },
  { value: "year-desc", label: "Más nuevos" },
  { value: "year-asc", label: "Más antiguos" },
];

function SortSelectInner({ defaultSort }: { defaultSort: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  function change(value: string) {
    const params = new URLSearchParams(searchParams.toString());
    params.delete("page");
    params.set("sort", value);
    router.push(`${pathname}?${params}`);
  }

  return (
    <label className="flex items-center gap-2 text-sm font-medium whitespace-nowrap">
      Ordenar por
      <select className={controlClass} value={searchParams.get("sort") ?? defaultSort} onChange={(e) => change(e.target.value)}>
        {SORT_OPTIONS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
      </select>
    </label>
  );
}

export function SortSelect(props: { defaultSort: string }) {
  return <Suspense fallback={<div className="h-10" />}><SortSelectInner {...props} /></Suspense>;
}
