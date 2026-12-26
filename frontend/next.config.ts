import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // La antigua sección Importar es ahora un filtro de la portada.
  async redirects() {
    return [{ source: "/importar", destination: "/?region=EU", permanent: true }];
  },
};

export default nextConfig;
