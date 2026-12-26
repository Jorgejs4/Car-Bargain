"use client";

import { usePathname } from "next/navigation";
import Link from "next/link";
import type { ReactNode } from "react";
import { buttonPrimary, buttonSecondary, EmptyState, Page, PageHeader } from "@/components/ui";
import { useSession } from "@/lib/session";

/** Muestra la página solo con sesión; sin ella, explica para qué hace falta. */
export function RequireSession({ title, reason, children }: { title: string; reason: string; children: ReactNode }) {
  const session = useSession();
  const back = `?volver=${encodeURIComponent(usePathname())}`;
  if (session) return children;
  return (
    <Page width="narrow">
      <PageHeader title={title} />
      {session === null ? (
        <EmptyState title="Cargando…" />
      ) : (
        <EmptyState title="Inicia sesión para continuar">
          <p>{reason}</p>
          <div className="mt-5 flex flex-wrap justify-center gap-3">
            <Link href={`/login${back}`} className={buttonPrimary}>Iniciar sesión</Link>
            <Link href={`/registro${back}`} className={buttonSecondary}>Crear una cuenta</Link>
          </div>
        </EmptyState>
      )}
    </Page>
  );
}
