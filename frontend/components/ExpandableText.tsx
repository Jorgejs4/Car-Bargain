"use client";

import { useState } from "react";
import { buttonSecondary } from "@/components/ui";

/** Texto del vendedor: si es largo, enseña el principio y deja abrir el resto. */
export function ExpandableText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 700 || text.split("\n").length > 10;
  return (
    <div className="max-w-[75ch]">
      <p className={`leading-relaxed whitespace-pre-wrap wrap-break-word ${long && !open ? "line-clamp-[10]" : ""}`}>{text}</p>
      {long && (
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className={`${buttonSecondary} mt-4`}>
          {open ? "Mostrar menos" : "Leer todo el texto"}
        </button>
      )}
    </div>
  );
}
