// oEmbed: GET /api/oembed?url=<адрес пина> → JSON с кодом iframe.
//
// Формат описан на oembed.com: многие площадки (форумы, редакции, мессенджеры)
// умеют развернуть ссылку в карточку по этому контракту, не зная Pinly.
// Ответ — только для страниц пина: чужие URL отклоняем.

import { NextRequest, NextResponse } from "next/server";
import { SITE_URL } from "@/lib/site";

const PIN_RE = new RegExp(`^${SITE_URL.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/pin/([\\w-]+)$`);

export function GET(req: NextRequest) {
  const url = req.nextUrl.searchParams.get("url") ?? "";
  const match = PIN_RE.exec(url.replace(/\/$/, ""));
  if (!match) {
    return NextResponse.json({ error: "unsupported url" }, { status: 404 });
  }
  const id = match[1];
  const iframe = `<iframe src="${SITE_URL}/embed/pin/${id}" width="480" height="640" frameborder="0" scrolling="no" allowfullscreen></iframe>`;
  return NextResponse.json(
    {
      version: "1.0",
      type: "rich",
      provider_name: "Pinly",
      provider_url: SITE_URL,
      title: "Pinly",
      width: 480,
      height: 640,
      html: iframe,
    },
    // встраивают с чужих доменов: CORS открыт специально
    { headers: { "Access-Control-Allow-Origin": "*" } },
  );
}
