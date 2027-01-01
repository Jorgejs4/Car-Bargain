"use client";

import { useRouter } from "next/navigation";
import { saveRegion, useRegion } from "@/lib/region";
import { DEFAULT_REGION, REGIONS } from "@/lib/regions";
import { controlClass, Field } from "@/components/ui";

/** Elegir comunidad recalcula impuestos en toda la web. */
export function RegionSelect({ fromServer }: { fromServer?: string }) {
  const router = useRouter();
  const region = useRegion(fromServer) ?? DEFAULT_REGION;
  return (
    <Field label="Mi comunidad autónoma">
      <select
        className={controlClass}
        value={region}
        onChange={(event) => {
          saveRegion(event.target.value);
          router.refresh();
        }}
      >
        {Object.entries(REGIONS).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
      </select>
    </Field>
  );
}
