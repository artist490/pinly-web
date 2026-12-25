"use client";

// Карточка пина в ленте: картинка в пропорции источника, ховер-оверлей с
// быстрым сохранением и названием.

import Image from "next/image";
import Link from "next/link";
import { memo, useState } from "react";
import {
  PIN_STATUS_LABELS,
  pinDisplayTitle,
  pinImageSize,
  pinImageUrl,
  pinSlides,
  type Pin,
} from "@/lib/pin";
import { MediaCarousel } from "@/components/ui/MediaCarousel";
import { SaveControls } from "@/components/pin/SaveControls";

// Пропорции карточек в masonry: 2 колонки на мобильном → 5 на широком экране.
export const CARD_SIZES =
  "(max-width: 640px) 48vw, (max-width: 1024px) 31vw, (max-width: 1280px) 24vw, 19vw";

export function PinImage({
  pin,
  preload = false,
  priority = false,
  onError,
  sizes = CARD_SIZES,
  className = "w-full rounded-2xl",
  wrapperClassName = "",
}: {
  pin: Pin;
  // preload = приоритет: fetchpriority=high + eager + <link rel=preload>.
  // Его дают карточкам над первым экраном; остальным — lazy.
  preload?: boolean;
  // priority = eager + fetchpriority=high. Docs этой версии прямо советуют
  // его вместо preload для картинок над экраном: <link rel=preload> на каждую
  // карточку конкурирует за канал с CSS и JS.
  priority?: boolean;
  sizes?: string;
  className?: string;
  // Классы обёртки (ячейки вокруг <img>): нужны там, где картинка должна
  // занимать всю полосу, а не пропорции самого пина — например, в коллаже
  // превью доски.
  wrapperClassName?: string;
  // Ошибка известна не только картинке: карточка без неё оставила бы пустую
  // ячейку с висящим оверлеем.
  onError?: () => void;
}) {
  const [error, setError] = useState(false);
  const src = pinImageUrl(pin);
  const [w, h] = pinImageSize(pin);
  // Абсолютный URL — это моки через weserv: их берёт сам браузер, потому
  // что сервер до weserv не достучится (оптимизатор next/image качает
  // картинку на своей стороне и вернул бы 504). Внутренние пути /api/img и
  // /api/uploads оптимизируются — это и есть основная экономия трафика.
  const external = src.startsWith("http");
  // Неопубликованный пин: файл отдаётся только сессии владельца, а у
  // серверного оптимизатора куки нет — превью владельца грузит браузер сам.
  const ownerGated = Boolean(pin.status && pin.status !== "published");
  const ratio = { aspectRatio: `${w} / ${h}` };

  // Никаких цветных заглушек: битая картинка — это отсутствие картинки.
  if (error) {
    return null;
  }

  return (
    // Коробка с aspect-ratio резервирует место всегда: картинка доезжает и
    // вставляется в уже готовую ячейку, сетка не перетекает. Пока байтов нет,
    // ячейка не белая дыра — под картинкой лежит скелетон, и закрытая ссылка
    // на доску в чате выглядит как «работы сейчас появятся», а не как пустой
    // сайт. JS для этого не нужен: картинка перекрывает скелетон сама.
    <div
      style={ratio}
      className={`pin-skeleton w-full overflow-hidden rounded-2xl ${wrapperClassName}`}
    >
      <Image
        src={src}
        alt={pin.alt || pinDisplayTitle(pin)}
        width={w}
        height={h}
        sizes={sizes}
        unoptimized={external || ownerGated}
        preload={preload}
        fetchPriority={priority || preload ? "high" : undefined}
        loading={preload || priority ? "eager" : "lazy"}
        onError={() => {
          setError(true);
          onError?.();
        }}
        className={className}
      />
    </div>
  );
}

export const PinCard = memo(function PinCard({
  pin,
  priority = false,
  preload = false,
  onDead,
}: {
  pin: Pin;
  priority?: boolean;
  preload?: boolean;
  /** Карточка не покажет картинку (ошибка загрузки или «меньше такого») —
   *  сетка должна убрать её ячейку, иначе на её месте остаётся дыра. */
  onDead?: (id: string) => void;
}) {
  const [failed, setFailed] = useState(false);
  const [hidden, setHidden] = useState(false);

  // «Меньше такого»: минус-сигнал для ленты; после успешной отправки карточка
  // сразу исчезает. Анонимам сервер отвечает 401 — просто ничего не меняем.
  const lessLikeThis = async () => {
    try {
      const res = await fetch("/api/feed/feedback", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ pinId: pin.id, kind: "less" }),
      });
      if (res.ok) {
        setHidden(true);
        onDead?.(pin.id);
      }
    } catch {
      // без сети карточка остаётся на месте
    }
  };

  // Битая картинка — это отсутствие карточки. А вот «ещё не загрузилась»
  // прятать перестали: раньше карточка висела в display:none до готовности
  // и опрашивала себя каждые 150 мс. В колонках это означало, что первые N
  // карточек появляются одним блоком и пересобирают раскладку (в профиле —
  // reflow на 55 мс и 453 узла). Место уже зарезервировано aspect-ratio у
  // коробки, поэтому достаточно не рисовать то, что упало.
  if (failed || hidden) return null;

  return (
    <div className="group relative">
      <Link
        href={`/pin/${pin.id}`}
        className="block cursor-zoom-in rounded-2xl outline-offset-4 transition-transform duration-200 ease-pop active:scale-[0.97]"
      >
        <div className="overflow-hidden rounded-2xl shadow-card transition-shadow duration-200 group-hover:shadow-overlay">
          <div className="transition-transform duration-200 ease-pop group-hover:scale-[1.02]">
            {/* Носители пина: одна обложка — как раньше, несколько слайдов —
                листаются свайпом, точками и стрелками, видео играет тихо. */}
            <MediaCarousel
              slides={pinSlides(pin)}
              unoptimized={Boolean(pin.status && pin.status !== "published")}
              alt={pin.alt || pin.title}
              cover={pinImageSize(pin)}
              sizes={CARD_SIZES}
              priority={priority}
              preload={preload}
              onError={() => {
                setFailed(true);
                onDead?.(pin.id);
              }}
            />
          </div>
        </div>
      </Link>
      {/* Затемнение — только там, где есть ховер. Градиент снизу, а не
          плоская маска: картинка остаётся на виду, а название читается.
          На тач-устройствах оверлея нет вовсе: карточка — чистая картинка,
          сохранить и прочитать название можно на странице пина. Раньше
          на мобильном висели кнопка «Сохранить» и серая плашка названия —
          первый вылезал за карточку, вторая выглядела как заглушка. */}
      <div className="pointer-events-none absolute inset-0 rounded-2xl bg-gradient-to-t from-black/70 via-black/20 to-transparent opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100" />

      {/* Причина показа: подпись в углу карточки. Видна всегда — на таче
          ховера нет, а объяснение в ленте нужно тем более там. */}
      {pin.reason ? (
        <span className="pointer-events-none absolute left-2 top-2 rounded-full bg-background/85 px-2 py-0.5 text-[11px] font-medium text-foreground">
          {pin.reason}
        </span>
      ) : null}

      {/* Статус отложенной публикации: виден только владельцу в его сетке,
          в публичной ленте таких пинов нет. Отклонённые/ошибочные — красным. */}
      {pin.status && pin.status !== "published" ? (
        <span
          className={`pointer-events-none absolute left-2 top-2 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
            pin.status === "rejected" || pin.status === "failed"
              ? "bg-danger text-white"
              : "bg-background/85 text-foreground"
          }`}
        >
          {PIN_STATUS_LABELS[pin.status]}
        </span>
      ) : null}

      {/* Действия: только по ховеру или фокусу клавиатурой (иначе
          «Сохранить» недостижим). Кликабельна сама кнопка, а не слой целиком:
          pointer-events на всём слое превращал наведённую мышью карточку в
          заглушку, и клик по картинке не открывал пин. */}
      <div className="pointer-events-none absolute inset-0 rounded-2xl opacity-0 transition-opacity duration-150 group-focus-within:opacity-100 group-hover:opacity-100">
        <div className="pointer-events-auto absolute right-2 top-2" onClick={(e) => e.preventDefault()}>
          {/* в доску неопубликованный пин не сохраняем: снапшот карточки светился бы раньше цензуры */}
          {!pin.status || pin.status === "published" ? <SaveControls pin={pin} /> : null}
        </div>
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault();
            void lessLikeThis();
          }}
          className="pointer-events-auto absolute bottom-2 right-2 rounded-full bg-background/85 px-2.5 py-1 text-[11px] font-medium text-foreground hover:bg-background"
        >
          Меньше такого
        </button>
        <p className="absolute bottom-3 left-3 right-28 truncate text-sm font-semibold text-white drop-shadow">
          {pinDisplayTitle(pin)}
        </p>
      </div>
    </div>
  );
});
