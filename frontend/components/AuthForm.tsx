"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { GoogleButton, useGoogleClientId } from "@/components/GoogleButton";
import { buttonPrimary, controlClass, Field, linkClass, Notice, Page, PageHeader } from "@/components/ui";
import { returnPath } from "@/lib/session";

export function AuthForm({
  title,
  intro,
  submitLabel,
  errorText,
  newAccount = false,
  other,
  onSubmit,
}: {
  title: string;
  intro: string;
  submitLabel: string;
  errorText: string;
  newAccount?: boolean;
  other: { href: string; label: string };
  onSubmit: (email: string, password: string) => Promise<unknown>;
}) {
  const router = useRouter();
  const googleClientId = useGoogleClientId();
  // Con Google activado, las cuentas nuevas solo se crean con él.
  const withPassword = !newAccount || googleClientId === null;
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "error" | "limited">("idle");

  function enter() {
    router.push(returnPath());
    router.refresh();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setState("sending");
    try {
      await onSubmit(email, password);
      enter();
    } catch (error) {
      setState(error instanceof Error && error.message.startsWith("API 429") ? "limited" : "error");
    }
  }

  return (
    <Page width="form">
      <PageHeader title={title}>{intro}</PageHeader>
      <form onSubmit={submit} className="space-y-5 rounded-lg bg-surface p-6">
        {googleClientId && <GoogleButton clientId={googleClientId} onSignedIn={enter} />}
        {withPassword && (
          <>
            {googleClientId && <p className="text-center text-sm text-muted">o con tu email</p>}
            {state === "error" && <Notice tone="bad">{errorText}</Notice>}
            {state === "limited" && <Notice tone="warn">Demasiados intentos. Espera unos minutos y vuelve a probar.</Notice>}
            <Field label="Email">
              <input required type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} className={controlClass} />
            </Field>
            <Field label={newAccount ? "Contraseña (8 caracteres como mínimo)" : "Contraseña"}>
              <input required minLength={8} type="password" autoComplete={newAccount ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} className={controlClass} />
            </Field>
            <button type="submit" disabled={state === "sending"} className={`${buttonPrimary} w-full`}>
              {state === "sending" ? "Enviando…" : submitLabel}
            </button>
          </>
        )}
        <p className="text-center text-sm"><Link href={other.href} onNavigate={(event) => { event.preventDefault(); router.push(other.href + window.location.search); }} className={linkClass}>{other.label}</Link></p>
      </form>
    </Page>
  );
}
