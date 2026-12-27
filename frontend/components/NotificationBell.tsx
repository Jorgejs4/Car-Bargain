"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { fetchNotifications, markNotificationRead, type NotificationItem } from "@/lib/api";
import { linkClass } from "@/components/ui";
import { useSession } from "@/lib/session";
import { countryName, fmtMoney } from "@/lib/format";

/** De qué avisa; los avisos antiguos no lo indican. */
function reason(body: NotificationItem["body"]): string | null {
  if (body?.kind === "price_drop" && typeof body.old_price === "number") return `Tu favorito ha bajado: antes ${fmtMoney(body.old_price)}`;
  if (body?.kind === "search" && typeof body.search === "string") return `${body.is_new ? "Nuevo" : "Cambio de precio"} en tu búsqueda «${body.search}»`;
  if (body?.kind === "deal") return "Cumple tus criterios";
  return null;
}

const REFRESH_MS = 15 * 60 * 1000;

/** Los avisos son de cada cuenta: sin sesión no hay campana. */
export function NotificationBell() {
  return useSession() ? <Bell /> : null;
}

function Bell() {
  const router = useRouter();
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const list = await fetchNotifications(true);
      setItems(list);
    } catch {
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const initial = window.setTimeout(() => { void load(); }, 0);
    // Los avisos se generan cuatro veces al día. Consultar más a menudo, o con
    // la pestaña oculta, solo mantiene encendida la base de datos.
    const t = setInterval(() => {
      if (!document.hidden) void load();
    }, REFRESH_MS);
    return () => {
      window.clearTimeout(initial);
      clearInterval(t);
    };
  }, [load]);

  const unread = items.length;

  async function openItem(n: NotificationItem) {
    if (n.status === "pending") {
      try {
        await markNotificationRead(n.id);
        setItems((prev) => prev.filter((x) => x.id !== n.id));
      } catch {
        // ignore
      }
    }
    router.push(`/listings/${n.listing_id}`);
    setOpen(false);
  }

  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-label={unread ? `Avisos: ${unread} sin leer` : "Avisos"}
        className="relative inline-flex size-10 items-center justify-center rounded-md text-muted transition-colors hover:bg-sunken hover:text-ink"
      >
        <svg viewBox="0 0 24 24" aria-hidden="true" className="size-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
          <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
          <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
        </svg>
        {unread > 0 && (
          <span aria-hidden="true" className="absolute top-0 right-0 inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1 text-xs font-bold text-white">
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="fixed inset-x-4 z-20 mt-2 rounded-lg border border-line bg-surface shadow-xl sm:absolute sm:inset-x-auto sm:right-0 sm:w-96">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <span className="font-semibold">Avisos</span>
            <Link href="/preferencias" onClick={() => setOpen(false)} className={`text-sm ${linkClass}`}>Configurar avisos</Link>
          </div>
          {items.length === 0 ? (
            <p className="p-4 text-sm text-muted">{loading ? "Cargando…" : "No hay avisos nuevos."}</p>
          ) : (
            <ul className="max-h-96 divide-y divide-line overflow-auto">
              {items.map((n) => {
                const { price, net_margin: margin, country } = n.body ?? {};
                const why = reason(n.body);
                return (
                  <li key={n.id}>
                    <button type="button" onClick={() => void openItem(n)} className="block w-full px-4 py-3 text-left text-sm hover:bg-sunken">
                      <span className="block font-semibold">{n.title}</span>
                      {why && <span className="mt-0.5 block wrap-break-word">{why}</span>}
                      <span className="mt-0.5 flex justify-between gap-3 text-muted">
                        <span>
                          {typeof price === "number" ? fmtMoney(price) : "Sin precio"}
                          {typeof country === "string" && ` en ${countryName(country)}`}
                        </span>
                        {typeof margin === "number" && margin > 0 && <span className="font-semibold text-save">{fmtMoney(margin)} netos</span>}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
