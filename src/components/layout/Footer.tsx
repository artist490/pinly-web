import Link from "next/link";

// Ссылки на правовые документы — на каждой странице (152-ФЗ требует, чтобы
// политика была доступна; 1253.1 ГК — чтобы правообладатель нашёл порядок заявлений).
export function Footer() {
  return (
    <footer className="mx-auto flex w-full max-w-shell flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 pb-24 pt-10 text-xs text-muted sm:pb-8">
      <nav className="flex flex-wrap gap-x-5 gap-y-2" aria-label="Правовая информация">
        <Link href="/privacy" className="hover:text-foreground hover:underline">
          Конфиденциальность
        </Link>
        <Link href="/terms" className="hover:text-foreground hover:underline">
          Пользовательское соглашение
        </Link>
        <Link href="/terms#copyright" className="hover:text-foreground hover:underline">
          Правообладателям
        </Link>
      </nav>
      <span className="rounded-md border border-border px-1.5 py-0.5 font-semibold tabular-nums">16+</span>
    </footer>
  );
}
