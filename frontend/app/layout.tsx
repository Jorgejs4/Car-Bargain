import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Barlow, Barlow_Condensed } from "next/font/google";
import Link from "next/link";
import "./globals.css";
import { SiteHeader } from "@/components/SiteHeader";

// Barlow parte de las matrículas y las señales de carretera.
const barlow = Barlow({
  variable: "--font-barlow",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const barlowCondensed = Barlow_Condensed({
  variable: "--font-barlow-condensed",
  subsets: ["latin"],
  weight: ["600"],
});

export const metadata: Metadata = {
  title: { default: "CarBargains", template: "%s | CarBargains" },
  description: "Coches de segunda mano en Europa por debajo de su valor de mercado y lo que cuesta importarlos",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="es"
      suppressHydrationWarning
      className={`${barlow.variable} ${barlowCondensed.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col">
        <SiteHeader />
        <main className="flex-1">{children}</main>
        <footer className="mt-8 border-t border-line">
          <div className="mx-auto flex max-w-7xl flex-wrap items-baseline justify-between gap-x-8 gap-y-3 px-4 py-6 text-sm text-muted sm:px-6">
            <p className="max-w-[65ch]">
              Los valores son estimaciones a partir de precios de anuncio, no de ventas cerradas.
            </p>
            <nav aria-label="Sistema" className="flex gap-5">
              <Link href="/health" className="hover:text-ink">Estado del sistema</Link>
              <Link href="/worker" className="hover:text-ink">Tareas automáticas</Link>
            </nav>
          </div>
        </footer>
      </body>
    </html>
  );
}
