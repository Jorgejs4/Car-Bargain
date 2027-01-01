import type { MetadataRoute } from "next";

/** Permite añadir la web a la pantalla de inicio; en iPhone es requisito para los avisos. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "CarBargains",
    short_name: "CarBargains",
    start_url: "/",
    display: "standalone",
    background_color: "#1b46b0",
    theme_color: "#1b46b0",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
  };
}
