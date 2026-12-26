"use client";

import { AuthForm } from "@/components/AuthForm";
import { register } from "@/lib/api";

export default function RegisterPage() {
  return (
    <AuthForm
      newAccount
      title="Crear una cuenta"
      intro="Guarda coches y búsquedas, y recibe avisos con tus propios criterios."
      submitLabel="Crear cuenta"
      errorText="No se pudo crear la cuenta. Comprueba el email y que la contraseña tenga al menos 8 caracteres."
      other={{ href: "/login", label: "Ya tengo cuenta" }}
      onSubmit={register}
    />
  );
}
