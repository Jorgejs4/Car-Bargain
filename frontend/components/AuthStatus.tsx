"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchMe, logout, type AuthUser } from "@/lib/api";
import { useSession } from "@/lib/session";
import { buttonSecondary } from "@/components/ui";

export function AuthStatus() {
  const [user, setUser] = useState<AuthUser | null>(null);

  const session = useSession();

  useEffect(() => {
    // Un 401 ya cierra la sesión; un fallo de red no debe cerrarla.
    if (session) fetchMe().then(setUser).catch(() => {});
  }, [session]);

  if (session === null) return null;
  if (!session) return <Link href="/login" className={buttonSecondary}>Iniciar sesión</Link>;
  return (
    <div className="flex items-center gap-3 text-sm">
      {user && <span className="max-w-48 truncate text-muted" title={user.email}>{user.email}</span>}
      <button type="button" onClick={() => { logout(); window.location.reload(); }} className={buttonSecondary}>
        Cerrar sesión
      </button>
    </div>
  );
}
