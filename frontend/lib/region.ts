"use client";

import { useSyncExternalStore } from "react";
import { REGION_COOKIE, parseRegion } from "@/lib/regions";

const CHANGE_EVENT = "carbargains:region";

function subscribe(onChange: () => void) {
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => window.removeEventListener(CHANGE_EVENT, onChange);
}

export function readRegion(): string | undefined {
  return parseRegion(document.cookie.match(new RegExp(`(?:^|; )${REGION_COOKIE}=([^;]*)`))?.[1]);
}

/** La comunidad elegida en este navegador; en el servidor, la que ya vino en la página. */
export function useRegion(fromServer?: string): string | undefined {
  return useSyncExternalStore(subscribe, readRegion, () => fromServer);
}

export function saveRegion(code: string) {
  document.cookie = `${REGION_COOKIE}=${code}; path=/; max-age=31536000; samesite=lax`;
  window.dispatchEvent(new Event(CHANGE_EVENT));
}
