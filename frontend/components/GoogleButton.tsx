"use client";

import Script from "next/script";
import { useEffect, useRef, useState } from "react";
import { Notice } from "@/components/ui";
import { fetchGoogleClientId, loginWithGoogle } from "@/lib/api";

interface GoogleId {
  initialize(options: { client_id: string; callback: (response: { credential: string }) => void }): void;
  renderButton(parent: HTMLElement, options: Record<string, string | number>): void;
}

declare global {
  interface Window {
    google?: { accounts: { id: GoogleId } };
  }
}

/** Botón oficial de Google. No aparece si el servidor no tiene el acceso configurado. */
export function GoogleButton({ onSignedIn }: { onSignedIn: () => void }) {
  const [clientId, setClientId] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const done = useRef(onSignedIn);

  useEffect(() => {
    done.current = onSignedIn;
  });

  useEffect(() => {
    // Sin respuesta queda el acceso con contraseña, que no depende de esto.
    fetchGoogleClientId().then(setClientId).catch(() => {});
  }, []);

  useEffect(() => {
    const google = window.google?.accounts.id;
    if (!ready || !clientId || !google || !container.current) return;
    google.initialize({
      client_id: clientId,
      callback: ({ credential }) => {
        setError(null);
        loginWithGoogle(credential).then(
          () => done.current(),
          (reason: unknown) =>
            setError(
              reason instanceof Error && reason.message.startsWith("API 409")
                ? "Ya hay una cuenta con este email: entra con tu contraseña."
                : "No se pudo entrar con Google. Inténtalo de nuevo o usa tu contraseña.",
            ),
        );
      },
    });
    // Google admite entre 200 y 400 px de ancho.
    const width = Math.min(400, Math.max(200, container.current.clientWidth));
    google.renderButton(container.current, { theme: "outline", size: "large", text: "continue_with", locale: "es", width });
  }, [ready, clientId]);

  if (!clientId) return null;
  return (
    <div className="space-y-3">
      <Script src="https://accounts.google.com/gsi/client" onReady={() => setReady(true)} />
      {error && <Notice tone="bad">{error}</Notice>}
      <div ref={container} className="flex min-h-11 w-full justify-center" />
      <p className="text-center text-sm text-muted">o con tu email</p>
    </div>
  );
}
