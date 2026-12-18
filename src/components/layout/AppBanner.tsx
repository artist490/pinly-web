// Баннер «Скачать приложение» на главной. Иллюстрация — справа (телефон с
// лентой), текст и CTA — слева; на телефоне картинка уходит под текст.
//
// Ссылка ведёт на APK, который лежит в public/downloads: так кнопка работает
// и на статическом хостинге без отдельного API.

import Image from "next/image";
import { IconDownload } from "@/components/ui/Icons";

export function AppBanner() {
  return (
    <section
      aria-labelledby="app-banner-title"
      className="mx-auto w-full max-w-shell-wide px-4 pb-5 pt-2 sm:pb-6 sm:pt-4"
    >
      <div className="overflow-hidden rounded-3xl border border-border-soft bg-surface-card">
        <div className="grid gap-5 p-5 sm:p-6 md:grid-cols-[minmax(0,1.05fr)_minmax(300px,0.95fr)] md:items-center md:gap-8">
          <div className="min-w-0">
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-accent-strong">
              Приложение Pinly
            </p>
            <h2
              id="app-banner-title"
              className="mt-2 text-2xl font-extrabold leading-tight sm:text-3xl"
            >
              Сохраняйте идеи в кармане
            </h2>
            <p className="mt-2 max-w-shell-text text-sm leading-relaxed text-muted sm:text-[15px]">
              Лента, поиск по фото, доски и уведомления — в приложении для Android.
              Сохраняйте находки в метро и возвращайтесь к ним без браузера.
            </p>
            <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2">
              <a
                href="/downloads/pinly.apk"
                download
                className="lg-cta inline-flex min-h-11 items-center gap-2 rounded-full px-5 text-sm font-semibold transition-transform active:scale-[0.98]"
              >
                <IconDownload size={16} />
                Скачать приложение
              </a>
              <span className="text-xs text-muted">Android · APK · 107 МБ</span>
            </div>
            <p className="mt-3 text-xs leading-relaxed text-muted">
              Скачайте файл и откройте его на телефоне. Если установка из неизвестного
              источника запрещена, Android предложит разрешить её для браузера.
            </p>
          </div>

          <div className="relative aspect-[16/9] overflow-hidden rounded-2xl border border-border-soft bg-[#f6f9f8]">
            <Image
              src="/brand/app-banner.jpg"
              alt="Смартфон с лентой идей Pinly и карточками-пинами"
              fill
              sizes="(max-width: 767px) 92vw, (max-width: 1240px) 44vw, 540px"
              className="object-cover"
            />
          </div>
        </div>
      </div>
    </section>
  );
}
