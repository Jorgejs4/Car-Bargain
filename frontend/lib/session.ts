import { useSyncExternalStore } from "react";
import { hasSession, SESSION_EVENT } from "@/lib/api";

function subscribe(onChange: () => void): () => void {
  window.addEventListener(SESSION_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(SESSION_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** `null` mientras no se sabe: el servidor no puede leer la sesión del navegador. */
export function useSession(): boolean | null {
  return useSyncExternalStore(subscribe, hasSession, () => null);
}

/** Dirección de acceso que devuelve a la página actual al terminar. */
export function loginHref(): string {
  return `/login?volver=${encodeURIComponent(window.location.pathname + window.location.search)}`;
}

/** Solo rutas de esta web: una dirección externa podría llevar a una página falsa. */
export function returnPath(): string {
  const path = new URLSearchParams(window.location.search).get("volver") ?? "/";
  return /^\/(?![/\\])/.test(path) ? path : "/";
}
