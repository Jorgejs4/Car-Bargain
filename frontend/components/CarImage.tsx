"use client";

import { useState } from "react";

/** Foto del anuncio. Las fuentes retiran las fotos antiguas: se avisa en vez de dejar un hueco roto. */
export function CarImage({ src, alt, className }: { src: string | undefined; alt: string; className: string }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) {
    return (
      <div className={`flex items-center justify-center bg-sunken text-sm text-muted ${className}`}>
        Sin foto disponible
      </div>
    );
  }
  // El servidor puede pintar la imagen antes de que React escuche `onError`.
  const check = (img: HTMLImageElement | null) => {
    if (img?.complete && img.naturalWidth === 0) setFailed(true);
  };
  return (
    // eslint-disable-next-line @next/next/no-img-element -- fotos de terceros; optimizarlas gastaría la cuota de Vercel
    <img ref={check} src={src} alt={alt} loading="lazy" onError={() => setFailed(true)} className={`object-cover ${className}`} />
  );
}
