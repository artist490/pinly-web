// Адрес клиента для Python-бэкенда.
//
// Браузер попадает в FastAPI только через rewrite'ы Next, а встроенный прокси
// Next не передаёт адрес клиента (proxy-request.js ставит лишь
// x-forwarded-host). Для бэкенда все посетители выглядели как 127.0.0.1:
// лимиты «N на IP» становились лимитами на весь сайт — 21-й вход за пять минут
// блокировал вход всем.
//
// Здесь дописываем настоящий адрес peer'а в конец X-Forwarded-For. Конец —
// потому что «последнее значение» читают и uvicorn (доверяет 127.0.0.1),
// и backend.ratelimit.client_ip: клиентский X-Forwarded-For остаётся слева и
// больше не может подменить адрес.
//
// Если перед Next стоит свой reverse proxy, который уже дописывает адрес
// клиента, а Next — лишь один из хопов: PINLY_FORWARD_CLIENT_IP=0 отключает
// эту прослойку (иначе последним окажется адрес прокси, и все снова съедутся
// в один бакет).
//
// register() вызывается один раз при старте сервера, до первого запроса
// (node_modules/next/dist/docs/app/api-reference/file-conventions/
// instrumentation.md); патчим node:http и ничего не держим на каждый запрос.
// Сам патч — в instrumentation-node.ts.

export async function register(): Promise<void> {
  // Сам патч живёт в отдельном модуле: импорт node:http нельзя держать здесь,
  // иначе сборщик поднимает его над проверкой и Edge-сборка не компилируется
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  if (process.env.PINLY_FORWARD_CLIENT_IP === "0") return;

  const { patchHttpServer } = await import("./instrumentation-node");
  await patchHttpServer();
}
