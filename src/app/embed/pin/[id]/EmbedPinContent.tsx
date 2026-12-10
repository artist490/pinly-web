"use client";

// Встраивание пина на чужих сайтах (план расширения, C1): лёгкая карточка
// для iframe без шапки, подвала и клиентских обвязок. Клик ведёт на сайт —
// встраивание это вход, а не копия страницы.

import Link from "next/link";
import { pinImageSize, pinSlides, type Pin } from "@/lib/pin";
import { MediaCarousel } from "@/components/ui/MediaCarousel";

export default function EmbedPinContent({ pin }: { pin: Pin }) {
  const [w, h] = pinImageSize(pin);
  return (
    <div className="w-full bg-background p-4">
      <div className="overflow-hidden rounded-2xl bg-surface-card shadow-card">
        <div className="overflow-hidden">
          <div className="transition-transform duration-200 ease-pop group-hover:scale-[1.02]">
            <MediaCarousel
              slides={pinSlides(pin)}
              alt={pin.alt || pin.title}
              cover={[w, h]}
              priority
            />
          </div>
        </div>
        <div className="p-3">
          <p className="truncate text-sm font-semibold">{pin.title}</p>
          <p className="mt-0.5 truncate text-xs text-muted">{pin.author}</p>
          {/* Ссылка на страницу пина: iframe сам по себе не кликается (перехват
              кликов внутри чужого сайта — поведение владельца), ведёт кнопка. */}
          <Link
            href={`/pin/${pin.id}`}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-2 inline-block rounded-full bg-accent-strong px-4 py-2 text-sm font-semibold text-white hover:opacity-90"
          >
            Смотреть на Pinly
          </Link>
        </div>
      </div>
    </div>
  );
}
