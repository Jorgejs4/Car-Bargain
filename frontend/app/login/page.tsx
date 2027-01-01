"use client";

import { AuthForm } from "@/components/AuthForm";
import { login } from "@/lib/api";

export default function LoginPage() {
  return (
    <AuthForm
      title="Iniciar sesión"
      intro="Accede a tus favoritos, búsquedas y avisos."
      submitLabel="Iniciar sesión"
      errorText="No se pudo iniciar sesión. Comprueba el email y la contraseña. Si has entrado con Google, usa su botón."
      other={{ href: "/registro", label: "Crear una cuenta" }}
      onSubmit={login}
    />
  );
}
