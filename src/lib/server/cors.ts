// CORS для Node-роутов ленты, картинок и фото-поиска.
//
// Зачем это вообще нужно, если сайт same-origin и CORS ему не требуется:
//  • веб-версия Expo (npx expo start --web) и отладчик в браузере ходят с
//    origin http://localhost:8081 — браузер применяет CORS и без заголовков
//    блокирует ответ;
//  • нативное приложение CORS не применяет вовсе (не браузер), поэтому для
//    него это не нужно, но и не мешает.
//
// Список origin'ов — тот же, что у Python-бэкенда (PINLY_CORS_ORIGINS), плюс
// dev-сервер Metro. Звёздочки нет намеренно: allowlist — единственный способ
// не открыть чужим страницам чтение ответов.
//
// Access-Control-Allow-Credentials НЕ ставим: /api/feed персонализируется
// cookie, и с credentials любой чужой сайт мог бы читать чужую ленту. Без
// этого заголовка браузер не отправит cookie кросс-доменно, а Bearer
// (нативный транспорт) credentials не требует.

const DEV_ORIGINS = ["http://localhost:8081", "http://127.0.0.1:8081"];

function allowedOrigins(): string[] {
  const fromEnv = (process.env.PINLY_CORS_ORIGINS ?? "")
    .split(",")
    .map((o) => o.trim())
    .filter(Boolean);
  return [...new Set([...DEV_ORIGINS, ...fromEnv])];
}

/** Заголовки CORS для запроса с этим Origin; без разрешённого origin — только Vary. */
export function corsHeaders(origin: string | null): Record<string, string> {
  // Ответ зависит от Origin в любом случае (даже когда Access-Control-Allow-Origin
  // не выдан): иначе публичный кэш, запомнивший ответ чужому Origin без Vary,
  // отдаст его разрешённому Origin без ACAO.
  if (!origin || !allowedOrigins().includes(origin)) return { Vary: "Origin" };
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    // Ответ зависит от Origin — прокси и браузер обязаны это учитывать.
    Vary: "Origin",
  };
}
