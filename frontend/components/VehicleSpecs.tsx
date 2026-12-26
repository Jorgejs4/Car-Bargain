import type { VehicleRead } from "@/lib/api";
import { DataList, DataRow } from "@/components/ui";
import { brandLabel, fmtKm, fuelLabel, transmissionLabel, versionLabel } from "@/lib/format";

/** Solo muestra los datos que se conocen. */
export function VehicleSpecs({ vehicle, mileage }: { vehicle: VehicleRead; mileage?: number | null }) {
  const rows: [string, string | number | null | undefined | false][] = [
    ["Marca", brandLabel(vehicle.brand)],
    ["Modelo", vehicle.model],
    ["Generación", vehicle.generation !== vehicle.model && vehicle.generation],
    ["Versión", versionLabel(vehicle)],
    ["Año", vehicle.year],
    ["Matriculación", vehicle.registration_date],
    ["Kilómetros", mileage != null && fmtKm(mileage)],
    ["Combustible", vehicle.fuel && fuelLabel(vehicle.fuel)],
    ["Cambio", vehicle.transmission && transmissionLabel(vehicle.transmission)],
    ["Tracción", vehicle.drivetrain],
    ["Potencia", vehicle.power_kw != null && `${Math.round(vehicle.power_kw)} kW (${Math.round(vehicle.power_kw * 1.35962)} CV)`],
    ["Cilindrada", vehicle.engine_cc != null && `${vehicle.engine_cc} cc`],
    ["Emisiones de CO₂", vehicle.co2_g_km != null && `${vehicle.co2_g_km} g/km`],
    ["Carrocería", vehicle.body_type],
  ];
  return (
    <DataList>
      {rows.filter(([, value]) => value).map(([label, value]) => <DataRow key={label} label={label}>{value}</DataRow>)}
    </DataList>
  );
}
