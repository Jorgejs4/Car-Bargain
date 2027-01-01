"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchMe, logout, type AuthUser } from "@/lib/api";
import { useSession } from "@/lib/session";
import { disablePush } from "@/lib/push";
import { buttonSecondary } from "@/components/ui";

export function AuthStatus() {
  const [user, setUser] = useState<AuthUser | null>(null);

  const session = useSession();

  useEffect(() => {
    // Un 401 ya cierra la sesión; un fallo de red no debe cerrarla.
    if (session) fetchMe().then(setUser).catch(() => {});
  }, [session]);

  async function signOut() {
    // Este móvil deja de recibir los avisos de la cuenta que sale; sin red, sale igual.
    await disablePush().catch(() => {});
    logout();
    window.location.reload();
  }

  if (session === null) return null;
  if (!session) return <Link href="/login" className={buttonSecondary}>Iniciar sesión</Link>;
  return (
    <div className="flex items-center gap-3 text-sm">
      {user && <span className="max-w-48 truncate text-muted" title={user.email}>{user.email}</span>}
      <button type="button" onClick={() => void signOut()} className={buttonSecondary}>
        Cerrar sesión
      </button>
    </div>
  );
}
