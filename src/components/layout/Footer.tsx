import Link from "next/link";

// Ссылки на правовые документы — на каждой странице (152-ФЗ требует, чтобы
// политика была доступна; 1253.1 ГК — чтобы правообладатель нашёл порядок заявлений).
// Сезонный переключатель живёт в /settings («Оформление»): футер — не место
// для настройки, здесь только обязательная информация.
// Стили стеклянной полосы — в блоке .site-footer* конца globals.css.
export function Footer() {
  return (
    <footer className="site-footer">
      <div className="mx-auto flex w-full max-w-shell flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 pb-24 pt-8 text-xs sm:pb-8">
        <nav className="flex flex-wrap gap-x-5 gap-y-2" aria-label="Правовая информация">
          <Link href="/privacy" className="site-footer-link">
            Конфиденциальность
          </Link>
          <Link href="/terms" className="site-footer-link">
            Пользовательское соглашение
          </Link>
          <Link href="/terms#copyright" className="site-footer-link">
            Правообладателям
          </Link>
        </nav>
        <div className="flex items-center gap-4">
          <span className="site-footer-age">16+</span>
        </div>
      </div>
    </footer>
  );
}
