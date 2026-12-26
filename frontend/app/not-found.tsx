import Link from "next/link";
import { EmptyState, linkClass, Page } from "@/components/ui";

export default function NotFound() {
  return (
    <Page>
      <EmptyState title="Esta página no existe">
        Puede que el anuncio se haya borrado. <Link href="/" className={linkClass}>Ver oportunidades</Link>
      </EmptyState>
    </Page>
  );
}
