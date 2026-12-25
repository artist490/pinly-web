// Модель пина: контракт, который разделяют моки, внешние источники
// (Openverse, музеи, Wikimedia), загрузки пользователей и клиентские карточки.
// Модуль клиент-безопасен: никаких node-импортов — из него собирают URL
// карточки в браузере.

import { MAX_SLIDES } from "@/lib/upload-limits";

// Жизненный цикл пина с аккаунта: рождается в processing, публикуется
// только после цензуры и обработки (backend/processing.py). У внешних
// источников и старых пинов статуса нет — они и так публичны.
export type PinStatus = "processing" | "published" | "rejected" | "needs_review" | "failed";

export const PIN_STATUS_LABELS: Record<PinStatus, string> = {
  processing: "Обрабатывается",
  published: "Опубликован",
  rejected: "Отклонён",
  needs_review: "На проверке",
  failed: "Ошибка обработки",
};

export type PinProcessingDetail = {
  reason?: string;
  error?: string;
  verdict?: string;
  maxNsfw?: number;
  scores?: { file: string; nsfw: number }[];
  summary?: string;
  reportReason?: string;
  violations?: {
    type: string;
    score: number;
    label?: string;
    url?: string;
    host?: string;
    signals?: string[];
  }[];
  skipped?: string[];
  toxicity?: Record<string, number> | null;
  spam?: { spam: number; ham: number } | null;
  phishing?: {
    urls?: {
      url: string;
      normalized: string;
      phishing: number;
      suspicious?: string[];
      trusted?: boolean;
    }[];
    max?: number;
  } | null;
  [key: string]: unknown;
};

export type PinProcessingStep = {
  step: string;
  status: string;
  detail?: PinProcessingDetail | null;
  attempts?: number;
  startedAt?: number | null;
  finishedAt?: number | null;
};

export type PinProcessing = {
  status: PinStatus;
  error?: string | null;
  steps: PinProcessingStep[];
};

export type Pin = {
  id: string;
  title: string;
  description: string;
  // Автоперевод названия/описания на русский (backend: шаг translate, локальный
  // OPUS-MT-tiny). Оригинал остаётся в title/description; пусто, если текст уже
  // русский или переводчик выключен.
  titleTranslated?: string;
  descriptionTranslated?: string;
  // Alt-описание картинки от ИИ (backend: pins.alt). У старых пинов и внешних
  // источников пусто — клиенты падают на title.
  alt?: string;
  category: string;
  tags: string[];
  author: string;
  width: number;
  height: number;
  seed: string;
  likes: number;
  // Поля динамических пинов (Openverse). У моков отсутствуют.
  sourceUrl?: string; // оригинальная картинка источника или наш /api/uploads/…
  pageUrl?: string; // страница источника (атрибуция)
  license?: string; // напр. "by-sa 2.0"
  licenseUrl?: string; // ссылка на условия лицензии (внешний пин)
  provider?: string; // напр. "flickr"
  // Поля пинов пользователей (id "up-…"). У остальных отсутствуют.
  userId?: string; // автор-пользователь (для «это мой пин»)
  authorAvatar?: string | null; // аватар автора из аккаунта
  saves?: number; // счётчик сохранений в доски
  // Носители пина: слайды, которые перелистывают, и видео. Пусто у внешних
  // источников и у всего, что создано до этой функции, — тогда карточка
  // живёт на sourceUrl (см. pinSlides).
  slides?: PinSlide[];
  // Почему пин показан в ленте («новое на Pinly», «похоже на ваши
  // сохранения»). Ставит лента при сборке страницы; вне ленты поля нет.
  reason?: string;
  // Отложенная публикация: статус пина с аккаунта и момент выхода на
  // витрину. processing прикладывается только в /api/my-pins.
  status?: PinStatus;
  publishedAt?: number | null;
  processing?: PinProcessing | null;
};

export type PinSlide = {
  kind: "image" | "video";
  url: string;
  width?: number | null;
  height?: number | null;
  durationMs?: number;
  posterUrl?: string; // у видео: кадр-обложка; без него <video> сам покажет первый
};

// Пины из чужих рук (содержимое досок, старые записи localStorage) могут
// приехать без размеров — дефолт нужен и для URL, и для next/image.
const DEFAULT_W = 800;
const DEFAULT_H = 1200;

export function pinImageSize(pin: Pick<Pin, "width" | "height">): [number, number] {
  return [pin.width || DEFAULT_W, pin.height || DEFAULT_H];
}

// Что показывать человеку: автоперевод, если он есть, иначе оригинал.
export function pinDisplayTitle(
  pin: Pick<Pin, "title" | "titleTranslated">,
): string {
  return pin.titleTranslated || pin.title;
}

export function pinDisplayDescription(
  pin: Pick<Pin, "description" | "descriptionTranslated">,
): string {
  return pin.descriptionTranslated || pin.description;
}

// Оригиналы источников отдаёт наш /api/img: flickr и wikimedia доступны
// только с сервера, плюс кэш на диске.
function proxyImage(url: string): string {
  return `/api/img?u=${encodeURIComponent(url)}`;
}

// Подпись источника: «flickr · CC by-sa 2.0». Лицензии у части источников нет
// (TheMealDB), и дописывать к пустому месту «CC » — значит соврать о правах.
// Формат значения разный у провайдеров: Openverse отдаёт «by-sa 2.0», Wikimedia
// — «CC BY-SA 4.0», поэтому CC дописываем только когда его нет в начале.
export function sourceLabel(pin: Pick<Pin, "provider" | "license">): string {
  const license = pin.license?.trim();
  const withCc = license
    ? /^cc/i.test(license) || /^public domain/i.test(license)
      ? license
      : `CC ${license}`
    : "";
  return [pin.provider, withCc].filter(Boolean).join(" · ");
}

export function pinImageUrl(
  pin: Pick<Pin, "id" | "seed" | "width" | "height" | "sourceUrl">,
): string {
  if (pin.sourceUrl) {
    // Свои пины: картинка уже лежит на нашем /api/uploads/…
    if (pin.sourceUrl.startsWith("/")) return pin.sourceUrl;
    return proxyImage(pin.sourceUrl);
  }
  // Мок: picsum.photos напрямую даёт 403, поэтому через weserv.
  const [w, h] = pinImageSize(pin);
  return `https://images.weserv.nl/?url=picsum.photos/seed/${pin.seed || pin.id}/${w}/${h}&q=80`;
}

// Для og:image и структурированных данных: у мока без sourceUrl картинка
// живёт на чужом weserv/picsum — в превью ссылки такой внешний апстрим не
// тянем. Свои и внешние пины идут через наш /api/uploads или /api/img.
export function pinOgImageUrl(
  pin: Pick<Pin, "id" | "seed" | "width" | "height" | "sourceUrl">,
): string | undefined {
  if (!pin.sourceUrl) return undefined;
  return pinImageUrl(pin);
}

/**
 * Носители пина в одном виде: всегда хотя бы один слайд.
 *
 * У пинов без таблицы носителей (внешние источники, всё созданное раньше)
 * единственный слайд — обложка, поэтому карточке не нужны две ветки рендера.
 */
export function pinSlides(pin: Pin): PinSlide[] {
  // Потолок слайдов сервер проверяет при создании, но доска хранит снапшот
  // карточки, присланный клиентом: без среза один чужой ответ превратил бы
  // карточку в ленту из сотни узлов.
  if (pin.slides?.length) return pin.slides.slice(0, MAX_SLIDES);
  const [w, h] = pinImageSize(pin);
  return [{ kind: "image", url: pinImageUrl(pin), width: w, height: h }];
}

export function pinHasVideo(pin: Pin): boolean {
  return Boolean(pin.slides?.some((slide) => slide.kind === "video"));
}

/** Понятная длина видео на бейдже: 0:07, 1:05, 1:02:03. */
export function formatMediaDuration(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const s = total % 60;
  const m = Math.floor(total / 60) % 60;
  const h = Math.floor(total / 3600);
  const pad = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}
