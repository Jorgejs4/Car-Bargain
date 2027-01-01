"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useSyncExternalStore } from "react";
import { linkClass } from "@/components/ui";

const KEY = "carbargains:lista";
const subscribe = () => () => {};

function Remember() {
  const pathname = usePathname();
  const query = useSearchParams().toString();
  useEffect(() => {
    sessionStorage.setItem(KEY, query ? `${pathname}?${query}` : pathname);
  }, [pathname, query]);
  return null;
}

/** Apunta la lista que se está viendo, con sus filtros y su página. */
export function RememberList() {
  return (
    <Suspense>
      <Remember />
    </Suspense>
  );
}

/** Vuelve a la última lista vista en esta pestaña; si no hay, a las oportunidades. */
export function BackLink() {
  const href = useSyncExternalStore(subscribe, () => sessionStorage.getItem(KEY) ?? "/", () => "/");
  return (
    <Link href={href} className={linkClass}>
      {href.startsWith("/historico") ? "Volver al histórico" : "Volver a oportunidades"}
    </Link>
  );
}
