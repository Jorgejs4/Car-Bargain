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

/** `undefined` mientras se pregunta al servidor; `null` si no tiene el acceso con Google. */
export function useGoogleClientId(): string | null | undefined {
  const [clientId, setClientId] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    // Sin respuesta queda el formulario; el servidor decide igualmente qué admite.
    fetchGoogleClientId().then(setClientId, () => setClientId(null));
  }, []);
  return clientId;
}

/** Botón oficial de Google. */
export function GoogleButton({ clientId, onSignedIn }: { clientId: string; onSignedIn: () => void }) {
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const done = useRef(onSignedIn);

  useEffect(() => {
    done.current = onSignedIn;
  });

  useEffect(() => {
    const google = window.google?.accounts.id;
    if (!ready || !google || !container.current) return;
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
                : "No se pudo entrar con Google. Inténtalo de nuevo.",
            ),
        );
      },
    });
    // Google admite entre 200 y 400 px de ancho.
    const width = Math.min(400, Math.max(200, container.current.clientWidth));
    google.renderButton(container.current, { theme: "outline", size: "large", text: "continue_with", locale: "es", width });
  }, [ready, clientId]);

  return (
    <div className="space-y-3">
      <Script src="https://accounts.google.com/gsi/client" onReady={() => setReady(true)} />
      {error && <Notice tone="bad">{error}</Notice>}
      <div ref={container} className="flex min-h-11 w-full justify-center" />
    </div>
  );
}
