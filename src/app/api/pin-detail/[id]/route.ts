// Деталь пина для клиентов вне сайта (нативное приложение).
//
// Зачем отдельный роут, если есть /api/pin/{id} в Python: тот знает только
// свои загрузки (id "up-…"). Внешние пины (Openverse, Met, Cleveland,
// Wikimedia, MealDB, Wallhaven, xkcd) живут в Node — их деталь собирает
// getPinById из src/lib/server/feed.ts, ходя к семи провайдерам и в дисковый
// кэш. Python о них не знает вовсе и отвечает 404.
//
// Роут отдаёт тот же объект Pin, что и лента: приложение получает деталь
// любым id, не различая источник.
//
// Путь — /api/pin-detail/:id, а не /api/pin/:id: второй уже занят rewrite'ом
// в Python (см. next.config.ts, toBackend("/api/pin/:pid/...")); перекрывать
// его значит сломать деталь своих пинов на сайте.

import { NextRequest, NextResponse } from "next/server";
import { getPinById } from "@/lib/server/feed";
import { corsHeaders } from "@/lib/server/cors";

export function OPTIONS(req: NextRequest) {
  return new NextResponse(null, {
    status: 204,
    headers: corsHeaders(req.headers.get("origin")),
  });
}

export async function GET(
  req: NextRequest,
  // Next 16: params — промис, синхронный доступ выпилен.
  ctx: { params: Promise<{ id: string }> },
) {
  const { id } = await ctx.params;
  const pin = await getPinById(id);
  const headers = corsHeaders(req.headers.get("origin"));

  if (!pin) {
    // 404 здесь значит «нет такого», а не сбой: приложение показывает
    // «Пин не найден», а не «Повторить».
    return NextResponse.json({ error: "pin_not_found" }, { status: 404, headers });
  }

  return NextResponse.json({ pin }, { headers });
}
