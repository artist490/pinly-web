// Страница ленты для клиентской догрузки (инфинити-скролл).
// Cookie сессии уходит в getFeedPage: при ней первые ~80% страницы —
// персональная подборка по вектору вкуса.

import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE, getFeedPage } from "@/lib/server/feed";
import { bearerFrom } from "@/lib/server/backend";
import { corsHeaders } from "@/lib/server/cors";

// Префлайт: браузер спрашивает разрешение до GET с Authorization (веб-версия
// Expo, отладчик). Нативному приложению префлайт не нужен.
export function OPTIONS(req: NextRequest) {
  return new NextResponse(null, {
    status: 204,
    headers: corsHeaders(req.headers.get("origin")),
  });
}

export async function GET(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  const category = searchParams.get("category") ?? undefined;
  const q = searchParams.get("q") ?? undefined;
  const cursor = Number(searchParams.get("cursor") ?? "0") || 0;
  // Сессия: приложение присылает Bearer, сайт — cookie. Обе формы ведут к
  // одному токену, дальше getFeedPage разницы не видит.
  const session =
    bearerFrom(req.headers.get("authorization")) ??
    req.cookies.get(SESSION_COOKIE)?.value ??
    null;

  const page = await getFeedPage({ category, q, cursor, session });
  return NextResponse.json(page, { headers: corsHeaders(req.headers.get("origin")) });
}
