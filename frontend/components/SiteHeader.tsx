"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { AuthStatus } from "@/components/AuthStatus";
import { NotificationBell } from "@/components/NotificationBell";
import { Stars } from "@/components/Plate";

const LINKS = [
  { href: "/", label: "Oportunidades" },
  { href: "/valorar", label: "Valorar un coche" },
  { href: "/historico", label: "Histórico" },
  { href: "/favoritos", label: "Favoritos" },
  { href: "/busquedas-guardadas", label: "Búsquedas" },
  { href: "/preferencias", label: "Avisos" },
];

export function SiteHeader() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  return (
    <header className="border-b border-line bg-surface">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 px-4 py-3 sm:px-6">
        <Link href="/" className="flex items-stretch overflow-hidden rounded-md border-2 border-ink" aria-label="CarBargains, inicio">
          <span className="flex items-center bg-plate px-1.5"><Stars className="size-5" /></span>
          <span className="bg-white px-2.5 py-0.5 font-display text-2xl leading-tight font-semibold text-[#15213b]">CarBargains</span>
        </Link>

        <div className="ml-auto flex items-center gap-2 lg:order-3">
          <NotificationBell />
          <div className="hidden lg:block"><AuthStatus /></div>
          <button
            type="button"
            aria-expanded={open}
            aria-controls="menu-principal"
            onClick={() => setOpen(!open)}
            className="min-h-10 rounded-md border border-control-line px-3 text-sm font-semibold lg:hidden"
          >
            {open ? "Cerrar" : "Menú"}
          </button>
        </div>

        <nav
          id="menu-principal"
          aria-label="Principal"
          className={`${open ? "flex" : "hidden"} basis-full flex-col gap-1 pt-3 lg:order-2 lg:flex lg:basis-auto lg:flex-row lg:pt-0`}
        >
          {LINKS.map(({ href, label }) => {
            const current = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={current ? "page" : undefined}
                onClick={() => setOpen(false)}
                className={`rounded-md px-3 py-2 font-medium transition-colors ${current ? "bg-sunken text-ink" : "text-muted hover:text-ink"}`}
              >
                {label}
              </Link>
            );
          })}
          <div className="pt-1 lg:hidden"><AuthStatus /></div>
        </nav>
      </div>
    </header>
  );
}
