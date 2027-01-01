"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CarImage } from "@/components/CarImage";

const ARROW =
  "absolute top-1/2 flex size-11 -translate-y-1/2 items-center justify-center rounded-md bg-black/65 text-white transition-colors hover:bg-black/85";

function Arrow({ direction, onClick }: { direction: "prev" | "next"; onClick: () => void }) {
  const prev = direction === "prev";
  return (
    <button type="button" aria-label={prev ? "Foto anterior" : "Foto siguiente"} onClick={onClick} className={`${ARROW} ${prev ? "left-3" : "right-3"}`}>
      <svg viewBox="0 0 24 24" aria-hidden="true" className="size-6" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
        <path d={prev ? "m15 5-7 7 7 7" : "m9 5 7 7-7 7"} />
      </svg>
    </button>
  );
}

export function ImageCarousel({ images, alt }: { images: string[]; alt: string }) {
  const [index, setIndex] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const count = images.length;
  const move = useCallback((delta: number) => setIndex((current) => (current + delta + count) % count), [count]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!dialog.current?.open) return;
      if (event.key === "ArrowLeft") move(-1);
      if (event.key === "ArrowRight") move(1);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [move]);

  if (!count) return <CarImage src={undefined} sizes="100vw" alt={alt} className="aspect-[4/3] w-full rounded-lg" />;
  const label = `${alt}, foto ${index + 1} de ${count}`;

  return (
    <div className="min-w-0 space-y-2">
      <div className="relative overflow-hidden rounded-lg bg-surface">
        <button type="button" onClick={() => dialog.current?.showModal()} aria-label={`Ampliar ${label}`} className="block w-full cursor-zoom-in">
          <CarImage key={images[index]} src={images[index]} alt={label} sizes="(min-width: 1024px) 60vw, 100vw" className="aspect-[4/3] w-full" />
        </button>
        {count > 1 && (
          <>
            <Arrow direction="prev" onClick={() => move(-1)} />
            <Arrow direction="next" onClick={() => move(1)} />
            <span className="pointer-events-none absolute right-3 bottom-3 rounded-sm bg-black/65 px-2 py-0.5 text-sm font-medium text-white tabular-nums">
              {index + 1} / {count}
            </span>
          </>
        )}
      </div>

      {count > 1 && (
        <ul className="flex gap-2 overflow-x-auto p-1">
          {images.map((image, i) => (
            <li key={image} className="shrink-0">
              <button
                type="button"
                aria-label={`Ver foto ${i + 1}`}
                aria-current={i === index}
                onClick={() => setIndex(i)}
                className={`block overflow-hidden rounded-sm ${i === index ? "ring-2 ring-link" : "opacity-75 hover:opacity-100"}`}
              >
                <CarImage src={image} sizes="80px" alt="" className="h-14 w-20" />
              </button>
            </li>
          ))}
        </ul>
      )}

      <dialog
        ref={dialog}
        aria-label={label}
        onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}
        className="m-0 h-dvh max-h-none w-screen max-w-none bg-black/90 text-white open:flex open:items-center open:justify-center"
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- foto de terceros a tamaño original */}
        <img src={images[index]} alt={label} loading="lazy" className="max-h-[92vh] max-w-[92vw] object-contain" />
        {count > 1 && <><Arrow direction="prev" onClick={() => move(-1)} /><Arrow direction="next" onClick={() => move(1)} /></>}
        <button type="button" onClick={() => dialog.current?.close()} className="absolute top-4 right-4 min-h-11 rounded-md bg-black/65 px-4 font-semibold hover:bg-black/85">
          Cerrar
        </button>
      </dialog>
    </div>
  );
}
