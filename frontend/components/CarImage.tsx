"use client";

import { useState } from "react";

const WIDTHS = [250, 480, 800];
// Algunos portales sirven la foto al tamaño que diga la dirección: «…/1200x900.webp».
const SIZED = /\/(\d+)x(\d+)(\.\w+)$/;

function variants(src: string): string | undefined {
  const match = SIZED.exec(src);
  if (!match) return undefined;
  const [, width, height, ext] = match;
  const smaller = WIDTHS.filter((w) => w < Number(width)).map(
    (w) => `${src.slice(0, match.index)}/${w}x${Math.round((w * Number(height)) / Number(width))}${ext} ${w}w`,
  );
  return [...smaller, `${src} ${width}w`].join(", ");
}

/** Foto del anuncio. Las fuentes retiran las fotos antiguas: se avisa en vez de dejar un hueco roto. */
export function CarImage({ src, alt, className, sizes }: { src: string | undefined; alt: string; className: string; sizes: string }) {
  const [failed, setFailed] = useState(false);
  // Si el portal no tiene un tamaño, se pide la foto tal cual antes de darla por perdida.
  const [original, setOriginal] = useState(false);
  const srcSet = src && !original ? variants(src) : undefined;
  if (!src || failed) {
    return (
      <div className={`flex items-center justify-center bg-sunken text-sm text-muted ${className}`}>
        Sin foto disponible
      </div>
    );
  }
  const fail = () => (srcSet ? setOriginal(true) : setFailed(true));
  // El servidor puede pintar la imagen antes de que React escuche `onError`.
  const check = (img: HTMLImageElement | null) => {
    if (img?.complete && img.naturalWidth === 0) fail();
  };
  return (
    // eslint-disable-next-line @next/next/no-img-element -- fotos de terceros; optimizarlas gastaría la cuota de Vercel
    <img key={original ? "original" : "sized"} ref={check} srcSet={srcSet} sizes={srcSet && sizes} src={src} alt={alt} loading="lazy" onError={fail} className={`object-cover ${className}`} />
  );
}
