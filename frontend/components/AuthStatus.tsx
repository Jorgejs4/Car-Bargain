"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchMe, logout, type AuthUser } from "@/lib/api";
import { buttonSecondary } from "@/components/ui";

export function AuthStatus() {
  const [user, setUser] = useState<AuthUser | null>(null);

  useEffect(() => {
    if (window.localStorage.getItem("carbargains_token")) fetchMe().then(setUser).catch(() => logout());
  }, []);

  if (!user) return <Link href="/login" className={buttonSecondary}>Iniciar sesión</Link>;
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="max-w-48 truncate text-muted" title={user.email}>{user.email}</span>
      <button type="button" onClick={() => { logout(); setUser(null); window.location.reload(); }} className={buttonSecondary}>
        Cerrar sesión
      </button>
    </div>
  );
}
