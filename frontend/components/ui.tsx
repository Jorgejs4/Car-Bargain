import type { ReactNode } from "react";

const BUTTON =
  "inline-flex min-h-10 items-center justify-center gap-2 rounded-md px-4 py-2 text-sm font-semibold transition-colors disabled:opacity-60";

export const buttonPrimary = `${BUTTON} bg-primary text-white hover:bg-primary-hover`;
export const buttonSecondary = `${BUTTON} border border-control-line bg-surface text-ink hover:bg-sunken`;
export const buttonDanger = `${BUTTON} border border-bad bg-surface text-bad hover:bg-bad-soft`;

export const linkClass = "font-medium text-link underline underline-offset-4 hover:no-underline";

export const controlClass =
  "min-h-10 w-full min-w-0 rounded-md border border-control-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted disabled:bg-sunken disabled:text-muted";

const WIDTHS = { wide: "max-w-7xl", narrow: "max-w-3xl", form: "max-w-md" };

export function Page({ width = "wide", children }: { width?: keyof typeof WIDTHS; children: ReactNode }) {
  return <div className={`mx-auto w-full space-y-6 px-4 py-8 sm:px-6 ${WIDTHS[width]}`}>{children}</div>;
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="space-y-2">
      <h1 className="font-display text-4xl leading-none font-semibold sm:text-5xl">{title}</h1>
      {children && <p className="max-w-[65ch] text-muted">{children}</p>}
    </div>
  );
}

export function Panel({ title, children, id }: { title?: string; children: ReactNode; id?: string }) {
  return (
    <section id={id} className="rounded-lg bg-surface p-5 sm:p-6">
      {title && <h2 className="mb-4 font-display text-2xl leading-tight font-semibold">{title}</h2>}
      {children}
    </section>
  );
}

export function DataList({ children }: { children: ReactNode }) {
  return <dl className="divide-y divide-line">{children}</dl>;
}

export function DataRow({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-6 py-2 text-sm">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right font-semibold">{children}</dd>
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex min-w-0 flex-col gap-1.5 text-sm font-medium">
      {label}
      {children}
    </label>
  );
}

const TONES = {
  info: "bg-sunken text-ink",
  good: "bg-save-soft text-save",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
};

export type Tone = keyof typeof TONES;

export function Notice({ tone = "info", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={`rounded-md px-4 py-3 text-sm ${TONES[tone]}`}>
      {children}
    </div>
  );
}

export function Tag({ tone = "info", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center rounded-sm px-2 py-0.5 text-sm font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg bg-surface px-6 py-14 text-center">
      <p className="font-display text-2xl font-semibold">{title}</p>
      {children && <div className="mx-auto mt-2 max-w-[55ch] text-muted">{children}</div>}
    </div>
  );
}
