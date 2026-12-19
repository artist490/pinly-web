import os from "node:os";
import type { NextConfig } from "next";

// IPv4-адреса этой машины в локальной сети. Dev-сервер отдаёт HMR и служебные
// скрипты только перечисленным origin'ам, а адрес выдаёт DHCP и он меняется:
// хардкод одного IP ломал гидратацию после каждого переезда на другую сеть.
const lanOrigins = Object.values(os.networkInterfaces())
  .flat()
  .filter((info): info is os.NetworkInterfaceInfo => Boolean(info))
  .filter((info) => !info.internal && info.family === "IPv4")
  .map((info) => info.address);

// canonical, og:url и sitemap строятся из NEXT_PUBLIC_SITE_URL; при пустом
// значении site.ts подставляет localhost:3000. Сайт при этом собирается и
// работает — просто все его адреса ведут на машинку разработчика. Проверка
// включается явным флагом, потому что CI и локальные прогоны собирают без
// боевого домена намеренно.
if (process.env.PINLY_REQUIRE_SITE_URL === "1" && !process.env.NEXT_PUBLIC_SITE_URL) {
  throw new Error(
    "NEXT_PUBLIC_SITE_URL пуст, а PINLY_REQUIRE_SITE_URL=1: соберётся сайт, у которого " +
      "canonical, og:image и sitemap.xml указывают на localhost. Задайте домен в окружении сборки.",
  );
}

// Same-origin прокси в Python-бэкенд: cookie-сессия ставится для домена сайта,
// поэтому CORS не нужен ни в браузере, ни в тестах.
//
// Список — то, чем владеет бэкенд. source и destination здесь всегда
// совпадают, поэтому один перечень префиксов вместо 25 рукописных пар:
// забытый подпуть — это не 404, а тихо вернувшийся Next-роут.
//
// Особые случаи отдельно: /api/feed и /api/img — роуты самого Next (у ленты
// оттуда только /api/feed/subscriptions), /api/pin/:pid/comments и /reactions живут внутри
// чужого префикса.
const BACKEND_PREFIXES = [
  "/api/auth",
  "/api/boards",
  "/api/likes",
  "/api/pins",
  "/api/uploads",
  "/api/users",
  "/api/notifications",
  // привязка WB Chat-бота: код из /settings и статус чата
  "/api/wbchat",
  // SSE-поток живых событий: обязательно через прокси, иначе EventSource
  // с 3000-го порта смотрит в Next-роут и получает 404
  "/api/live",
  "/api/media",
  "/api/comments",
  "/api/chats",
  "/api/messages",
  "/api/tags",
  "/api/reports",
  "/api/admin",
  "/api/groups",
  // push-токены устройств нативного приложения (POST /api/devices*) и
  // апелляции отклонённых пинов: без прокси приложение получает 404,
  // хотя на бэкенде роуты есть.
  "/api/devices",
  "/api/appeals",
  // история поиска (запись текстовых/фото-запросов) — персональная лента
  "/api/search/history",
  // социальный слой: рекомендации авторов/досок и челлендж недели
  "/api/me",
  "/api/challenges",
];

const BACKEND_EXACT = [
  // События продукта: POST принимает бэкенд (пишет в свою SQLite).
  "/api/ev",
  "/api/ev/summary",
  "/api/ev/board",
  // Цифры по своим пинам на странице профиля
  "/api/ev/author",
  "/api/img/download",
  "/api/feed/subscriptions",
  "/api/feed/feedback",
  // Нативное приложение ходит в те же роуты напрямую по LAN-адресу сайта:
  // без этих точных путей его «свои пины» и счётчики пустые (404).
  "/api/my-pins",
  "/api/user-pins",
  "/api/saves-count",
  "/api/taste/pins",
  "/api/taste/profile",
];

function toBackend(backend: string, path: string) {
  return { source: path, destination: `${backend}${path}` };
}

// Заголовки безопасности ставятся один раз на весь сайт, а не в каждом роуте.
// CSP — единственный слой, который переживает ошибку в рендере: без него любая
// инъекция в разметку исполняется с полными правами страницы.
//
// script-src с 'unsafe-inline' — вынужденно: Next 16 инлайнит в HTML
// RSC-пейлоад (`self.__next_f.push(...)`) и `self.__next_r`. Без
// 'unsafe-inline' браузер блокирует их, и гидрация не стартует вообще:
// клиентские компоненты навсегда остаются в «Загрузка…».
// Свои скрипты (тема и заставка) по-прежнему вынесены в public/js/*.js,
// так что инлайн-кода в приложении нет — ослабление касается только
// служебных вставок Next.
//
// Строгий вариант — nonce через proxy.ts — здесь недоступен: nonce требует
// динамического рендера каждого запроса и несовместим с PPR
// (cacheComponents), который включён ниже. Вернуться к нему можно вместе с
// отказом от PPR.
//
// 'unsafe-eval' и ws: нужны только dev-серверу (HMR и React Refresh). В
// прод-сборку они не попадают — иначе CSP перестаёт что-либо значить.
const isDev = process.env.NODE_ENV !== "production";

const CSP = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  // свои /api/img и /api/uploads, оптимизатор next/image (self),
  // data:/blob: для превью и офлайн-кэша service worker'а
  "img-src 'self' data: blob: https://images.weserv.nl",
  "media-src 'self' blob:",
  `connect-src 'self'${isDev ? " ws: wss:" : ""}`,
  "font-src 'self'",
  "worker-src 'self'",
  "manifest-src 'self'",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const SECURITY_HEADERS = [
  { key: "Content-Security-Policy", value: CSP },
  // Браузеру нечего угадывать тип. Загрузки и прокси уже отдают nosniff,
  // здесь — на весь сайт, включая HTML-страницы.
  { key: "X-Content-Type-Options", value: "nosniff" },
  // Встраиваний нет ни у одного экрана: форма входа в iframe — это кликджекинг
  { key: "X-Frame-Options", value: "DENY" },
  // Полный адрес страницы уходит только на свой origin; внешним хостам
  // (CDN картинок) достаётся лишь имя домена
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
];

const nextConfig: NextConfig = {
  cacheComponents: true,
  // Dev-ресурсы (HMR, служебные скрипты) по умолчанию отдаются только localhost;
  // без этого страница с телефона по LAN-адресу не гидратируется.
  allowedDevOrigins: ["192.168.0.162", ...lanOrigins],
  partialPrefetching: true,
  async headers() {
    return [
      {
        // Встраивание пина на чужих сайтах (C1): iframe разрешён всем.
        // X-Frame-Options не отправляем вовсе — он не умеет «только разрешённым»;
        // CSP frame-ancestors * заменяет его на этом пути.
        source: "/embed/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: `default-src 'self'; img-src 'self' data: blob: https://images.weserv.nl; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; font-src 'self'; frame-ancestors *`,
          },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
      {
        // Service worker обязан обновляться: браузер проверяет скрипт на
        // каждый заход, и кэш здесь ломал бы обновления бэкенда логики.
        source: "/sw.js",
        headers: [
          { key: "Cache-Control", value: "no-cache" },
          ...SECURITY_HEADERS,
        ],
      },
      {
        // Всё остальное, включая ответы проксированного /api/*: заголовки
        // должны быть и на JSON, и на HTML — перебор путей и MIME-sniffing
        // начинаются именно с ответов API.
        // /embed (и /embed/*) исключён: заголовки Next накапливает, и общее
        // правило перезаписало бы frame-ancestors * на 'none' и вернуло
        // X-Frame-Options: DENY, запретив встраивание пина на чужих сайтах.
        source: "/((?!embed(?:/|$)).*)",
        headers: SECURITY_HEADERS,
      },
    ];
  },
  async rewrites() {
    const backend = process.env.ACCOUNTS_BACKEND_URL ?? "http://127.0.0.1:8000";
    return {
      afterFiles: [
        ...BACKEND_PREFIXES.flatMap((prefix) => [
          toBackend(backend, prefix),
          toBackend(backend, `${prefix}/:path*`),
        ]),
        ...BACKEND_EXACT.map((path) => toBackend(backend, path)),
        toBackend(backend, "/api/pin/:pid/comments"),
        toBackend(backend, "/api/pin/:pid/savers"),
        toBackend(backend, "/api/pin/:pid/reactions"),
        toBackend(backend, "/api/pin/:pid/reactions/:kind"),
        // Деталь своего пина и «похожие пины» нужны приложению так же,
        // как комментарии: раньше rewrite их не покрывал, и блок похожих
        // пинов в приложении всегда был пуст (404).
        toBackend(backend, "/api/pin/:pid/similar"),
        toBackend(backend, "/api/pin/:pid"),
      ],
    };
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  images: {
    // AVIF для всего, что его понимает: те же 384px весят заметно меньше WebP.
    formats: ["image/avif", "image/webp"],
    // Оптимизированные варианты живут сутки — столько же, сколько кэш ленты.
    minimumCacheTTL: 86400,
    // Ограниченный набор ширины: 100..7000 с шагом выносил в кэш отдельную
    // копию на каждый размер. 12 значений вместо 17 — не вкусовщина, а потолок
    // того, что сайт действительно рисует: карточка ленты на широком экране
    // при DPR 2 — ~730 px, крупный носитель на странице пина — ~1536 px
    // (45vw от 1920 при DPR 2). Каждый кандидат живёт и в HTML (~1,5 КБ на
    // картинку), и в <link rel=preload> первых карточек, поэтому список
    // измеряется байтами, которые летят пользователю.
    deviceSizes: [390, 768, 1024, 1280, 1536],
    imageSizes: [96, 128, 192, 256, 384, 512, 640],
    // Моки ленты едут через weserv (picsum блокирует хотлинкинг), остальные
    // картинки — внутренние пути /api/img и /api/uploads.
    remotePatterns: [{ protocol: "https", hostname: "images.weserv.nl" }],
    // Внутренние пути next/image пропускает только перечисленные в
    // localPatterns; у /api/img адрес источника живёт в query, поэтому
    // search не ограничиваем — сам прокси уже проверяет хосты.
    localPatterns: [
      { pathname: "/api/img" },
      { pathname: "/api/uploads/**" },
      // Знак в шапке и на заставке: 186-килобайтный PNG отдавался как есть,
      // хотя на экране это 36 и 64 px. Через оптимизатор те же пиксели весят
      // единицы килобайт (см. docs/performance.md).
      { pathname: "/logo-mark.png" },
      // Иллюстрация баннера «Скачать приложение» на главной.
      { pathname: "/brand/app-banner.jpg" },
    ],
  },
};

export default nextConfig;
